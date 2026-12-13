"""The front-door record (PN-16 S2/S3): what `serve` published.

`serve` only PRINTS the tailscale command, so nothing used to remember
what was published — and nothing stopped an `unserve` from retiring a
mapping that belongs to another service. The record is a single 0600
JSON file under the state dir holding non-secret facts only: the
target, the ports, the resolved URL, a timestamp and the exact command
the verb printed. A later `serve` replaces it.

The live-mapping lookup follows the same ``Web``/``Handlers``/``Proxy``
shape ``ops_cli._tailscale_serve_url`` already parses — no second
parser of the tailscale status.
"""

from __future__ import annotations

import json

from herdr_brain import front_door


class TestRecord:
    def test_roundtrip_save_load(self, tmp_path):
        entry = {
            "version": 1,
            "target": "http://127.0.0.1:8741",
            "target_port": 8741,
            "port": 8443,
            "root": False,
            "url": "https://node.tail.ts.net:8443",
            "ts": "2026-12-13T09:00:00+00:00",
            "command": "tailscale serve --bg --https=8443 http://127.0.0.1:8741",
        }
        path = front_door.save(tmp_path, entry)
        assert path == tmp_path / "front-door.json"
        assert front_door.load(tmp_path) == entry

    def test_the_record_is_owner_only(self, tmp_path):
        front_door.save(tmp_path, {"version": 1, "command": "x"})
        assert (tmp_path / "front-door.json").stat().st_mode & 0o777 == 0o600

    def test_only_non_secret_fields_persist(self, tmp_path):
        path = front_door.save(
            tmp_path,
            {"version": 1, "command": "c", "token": "must-not-persist"},
        )
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "token" not in data
        assert set(data) <= front_door.RECORD_FIELDS

    def test_a_later_save_replaces_the_record(self, tmp_path):
        front_door.save(tmp_path, {"version": 1, "port": 8443})
        front_door.save(tmp_path, {"version": 1, "port": 443})
        assert front_door.load(tmp_path)["port"] == 443
        assert len(list(tmp_path.glob("*"))) == 1  # no temp litter

    def test_missing_or_broken_record_loads_as_none(self, tmp_path):
        assert front_door.load(tmp_path) is None
        (tmp_path / "front-door.json").write_text("{corrupt", encoding="utf-8")
        assert front_door.load(tmp_path) is None


class TestLiveMappingTargets:
    STATUS = json.dumps({
        "Web": {
            "node.tail.ts.net:8443": {
                "Handlers": {"/": {"Proxy": "http://127.0.0.1:8741"}}
            },
            "other.tail.ts.net:443": {
                "Handlers": {"/": {"Proxy": "http://127.0.0.1:8787"}}
            },
        }
    })

    def test_the_mapping_on_the_asked_port(self):
        assert front_door.live_mapping_targets(self.STATUS, 8443) == {
            "http://127.0.0.1:8741"
        }
        assert front_door.live_mapping_targets(self.STATUS, 443) == {
            "http://127.0.0.1:8787"
        }

    def test_no_mapping_on_the_port_is_empty(self):
        assert front_door.live_mapping_targets(self.STATUS, 9999) == set()

    def test_unparseable_status_is_empty(self):
        assert front_door.live_mapping_targets("not json", 443) == set()

    def test_the_bare_port_key_shape_also_matches(self):
        status = json.dumps(
            {"Web": {"443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8741"}}}}}
        )
        assert front_door.live_mapping_targets(status, 443) == {
            "http://127.0.0.1:8741"
        }
