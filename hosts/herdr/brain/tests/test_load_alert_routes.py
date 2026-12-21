"""GET/PUT /load/alerts (P132-08b): the HTTP wiring of the P132-08a store.

``loadmon.read_alert_config`` / ``write_alert_rows`` decide what the file
holds; these routes only expose them. Pinned through the public interface:

- S1: GET = the rows ``validate_alerts`` accepts + its issues verbatim +
  the file path.
- S2: a PUT with any invalid row is a 422 carrying the validator's issue
  and the file is byte-identical afterwards (hash invariant).
- S3: a valid PUT replaces the file atomically (0600), ``AlertStore``
  serves the new rows without a restart, and one audit line records it.
- S4: only the documented ``[[alerts]]`` table is regenerated (Q22).
- S5: concurrent writers (PUT vs PUT, PUT vs an external CLI-style
  replace) leave one complete, valid file: the last write wins.
- Write gate: PUT is a device + Origin write; GET stays a read.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import loadmon
from herdr_brain import pairing
from herdr_brain import server as server_module
from herdr_brain.config import Settings
from herdr_brain.secrets_mask import mask_text
from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK, TSNET, FakeTools

MIXED = (
    "# operator comment\n"
    '[[alerts]]\nmetric = "cpu"\nthreshold = 95\n'
    '[[alerts]]\nmetric = "bogus"\nthreshold = 1\n'
    '[[alerts]]\nmetric = "disk"\nthreshold = 90\npath = "/data"\n'
    '[[alerts]]\nmetric = "ram"\nthreshold = 90\nsurprise = true\n'
)

# Synthetic, secret-shaped (never a real credential).
SECRET_BODY = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
SECRET = "sk-ant-api03-" + SECRET_BODY

CPU = {"metric": "cpu", "threshold": 90}
DISK = {"metric": "disk", "threshold": 85, "path": "/data", "reannounce_s": 120}
NET = {"metric": "net_rx", "threshold": 1_000_000, "iface": "eth0", "enabled": False}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def config_dir(tmp_path, monkeypatch) -> Path:
    directory = tmp_path / "cfg" / "herdr-brain"
    directory.mkdir(parents=True)
    monkeypatch.setenv("HERDR_BRAIN_CONFIG_DIR", str(directory))
    return directory


@pytest.fixture
def alerts_file(config_dir) -> Path:
    return config_dir / loadmon.FILE_ALERTS


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "state"


def make_app(tmp_path, monkeypatch, **overrides):
    monkeypatch.setattr(server_module, "BrainTools", FakeTools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(tmp_path / "audio"),
        "state_dir": str(tmp_path / "state"),
    }
    kwargs.update(overrides)
    return server_module.create_app(settings=Settings(**kwargs))


@pytest.fixture
def app(tmp_path, monkeypatch, config_dir):
    return make_app(tmp_path, monkeypatch)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, base_url=LOOPBACK)


def put(client, rows, **kw):
    return client.put("/load/alerts", json={"rows": rows}, **kw)


def audit_events(state: Path) -> list:
    path = state / "audit.log"
    if not path.exists():
        return []
    lines = [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]
    return [line for line in lines if line["action"] == "load.alerts.write"]


def leftovers(directory: Path) -> list:
    return [p.name for p in directory.iterdir() if p.name != loadmon.FILE_ALERTS]


# ── S1: GET ──────────────────────────────────────────────────────────────


class TestGet:
    def test_s1_mixed_file_returns_validated_rows_issues_and_path(
        self, client, alerts_file
    ):
        alerts_file.write_text(MIXED, encoding="utf-8")
        resp = client.get("/load/alerts")
        assert resp.status_code == 200
        body = resp.json()

        expected_rows, expected_issues = loadmon.validate_alerts(
            tomllib.loads(MIXED), file_name=loadmon.FILE_ALERTS
        )
        assert body["rows"] == [
            {
                "metric": r.metric,
                "threshold": r.threshold,
                "path": r.path,
                "iface": r.iface,
                "reannounce_s": r.reannounce_s,
                "enabled": r.enabled,
            }
            for r in expected_rows
        ]
        assert [r["metric"] for r in body["rows"]] == ["cpu", "disk"]
        assert body["issues"] == [
            {"file": i.file, "row": i.row, "reason": i.reason} for i in expected_issues
        ]
        assert [i["row"] for i in body["issues"]] == [2, 4]
        assert body["issues"][1]["reason"] == "unknown field 'surprise'"
        assert body["path"] == str(alerts_file)

    def test_s1_missing_file_is_an_honest_empty_answer(self, client, alerts_file):
        assert not alerts_file.exists()
        resp = client.get("/load/alerts")
        assert resp.status_code == 200
        assert resp.json() == {"rows": [], "issues": [], "path": str(alerts_file)}
        assert not alerts_file.exists()  # a read never creates the file

    def test_s1_unparsable_file_reports_one_file_level_issue(
        self, client, alerts_file
    ):
        alerts_file.write_text("[[alerts\nmetric =", encoding="utf-8")
        body = client.get("/load/alerts").json()
        assert body["rows"] == []
        assert len(body["issues"]) == 1 and body["issues"][0]["row"] == 0

    def test_s1_an_operator_edited_oversized_number_is_an_issue_not_a_500(
        self, client, alerts_file
    ):
        alerts_file.write_text(
            '[[alerts]]\nmetric = "cpu"\nthreshold = 1' + "0" * 400 + "\n",
            encoding="utf-8",
        )
        resp = client.get("/load/alerts")
        assert resp.status_code == 200
        body = resp.json()
        assert body["rows"] == [] and len(body["issues"]) == 1

    def test_s1_get_does_not_modify_the_file(self, client, alerts_file):
        alerts_file.write_text(MIXED, encoding="utf-8")
        before = sha(alerts_file)
        client.get("/load/alerts")
        assert sha(alerts_file) == before


# ── S2: rejected PUT leaves the file untouched ───────────────────────────


class TestRejectedPut:
    def test_s2_invalid_row_is_422_with_the_issue_and_file_untouched(
        self, client, alerts_file
    ):
        alerts_file.write_text(MIXED, encoding="utf-8")
        before = sha(alerts_file)
        mtime = alerts_file.stat().st_mtime_ns
        resp = put(client, [CPU, {"metric": "bogus", "threshold": 1}])
        assert resp.status_code == 422
        issues = resp.json()["detail"]["issues"]
        assert len(issues) == 1
        assert issues[0]["row"] == 2
        assert issues[0]["reason"].startswith("metric must be one of")
        assert sha(alerts_file) == before
        assert alerts_file.stat().st_mtime_ns == mtime
        assert leftovers(alerts_file.parent) == []

    def test_s2_healthy_siblings_do_not_rescue_a_bad_batch(
        self, client, alerts_file
    ):
        resp = put(client, [CPU, {"metric": "ram", "threshold": 90, "surprise": 1}, DISK])
        assert resp.status_code == 422
        assert not alerts_file.exists()  # no file is created by a rejection

    @pytest.mark.parametrize(
        "row",
        [
            "cpu",
            {"metric": "cpu", "threshold": -5},
            {"metric": "cpu", "threshold": True},
            {"metric": "cpu", "threshold": 10**400},
            {"metric": "cpu", "threshold": 90, "path": "/x"},
            {"metric": "ram", "threshold": 90, "enabled": "yes"},
        ],
    )
    def test_s2_every_validator_rejection_is_a_422_never_a_500(
        self, client, alerts_file, row
    ):
        alerts_file.write_text(MIXED, encoding="utf-8")
        before = sha(alerts_file)
        resp = put(client, [row])
        assert resp.status_code == 422
        assert resp.json()["detail"]["issues"]
        assert sha(alerts_file) == before

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"rows": "cpu"},
            {"rows": {"metric": "cpu"}},
            {"rows": [CPU], "extra": 1},
            [CPU],
        ],
    )
    def test_s2_malformed_envelope_is_422_and_file_untouched(
        self, client, alerts_file, payload
    ):
        alerts_file.write_text(MIXED, encoding="utf-8")
        before = sha(alerts_file)
        resp = client.put("/load/alerts", json=payload)
        assert resp.status_code == 422
        assert sha(alerts_file) == before

    # C5: a 422 must never echo a client value. Pydantic's default error
    # detail carries ``input`` (the raw body part), so the envelope is
    # validated by hand and only fixed messages / masked validator issues
    # may leave.
    @pytest.mark.parametrize(
        "make_request",
        [
            pytest.param(
                lambda c: c.put("/load/alerts", json={"rows": [], "unknown": SECRET}),
                id="unknown-field",
            ),
            pytest.param(
                lambda c: c.put("/load/alerts", json={"rows": SECRET}),
                id="rows-as-string",
            ),
            pytest.param(
                lambda c: c.put(
                    "/load/alerts",
                    json={
                        "rows": [
                            {"metric": "disk", "threshold": 1, "path": f"/{SECRET}"}
                            for _ in range(101)
                        ]
                    },
                ),
                id="too-many-rows",
            ),
            pytest.param(
                lambda c: c.put("/load/alerts", json={SECRET: 1, "rows": []}),
                id="secret-as-key",
            ),
            pytest.param(
                lambda c: c.put("/load/alerts", json=[SECRET]),
                id="body-is-a-list",
            ),
            pytest.param(
                lambda c: c.put(
                    "/load/alerts",
                    content=f'{{"rows": [], "k": "{SECRET}"'.encode(),
                    headers={"content-type": "application/json"},
                ),
                id="malformed-json",
            ),
        ],
    )
    def test_c5_malformed_envelope_422_never_echoes_client_input(
        self, client, alerts_file, state, make_request
    ):
        assert mask_text(SECRET) != SECRET  # the fixture is a detected secret
        alerts_file.write_text(MIXED, encoding="utf-8")
        before = sha(alerts_file)
        resp = make_request(client)
        assert resp.status_code == 422
        assert SECRET not in resp.text
        assert SECRET_BODY not in resp.text
        detail = resp.json()["detail"]
        assert "input" not in json.dumps(detail)
        assert "ctx" not in json.dumps(detail)
        assert sha(alerts_file) == before
        assert audit_events(state) == [] or SECRET not in json.dumps(audit_events(state))

    def test_c5_validator_issue_reasons_are_masked_in_the_422(
        self, client, alerts_file
    ):
        resp = put(client, [{"metric": "cpu", "threshold": 90, SECRET: 1}])
        assert resp.status_code == 422
        issues = resp.json()["detail"]["issues"]
        assert issues and issues[0]["row"] == 1
        assert SECRET not in resp.text

    def test_c5_a_valid_envelope_with_an_invalid_row_keeps_the_verbatim_issue(
        self, client, alerts_file
    ):
        resp = put(client, [{"metric": "bogus", "threshold": 1}])
        assert resp.status_code == 422
        (issue,) = resp.json()["detail"]["issues"]
        assert issue["reason"].startswith("metric must be one of")

    def test_s2_rejection_is_audited_without_content(self, client, alerts_file, state):
        resp = put(client, [{"metric": "bogus-SECRETISH", "threshold": 1}])
        assert resp.status_code == 422
        (event,) = audit_events(state)
        assert event["detail"] == {"outcome": "rejected", "count": 1, "issues": 1}
        assert "bogus-SECRETISH" not in json.dumps(event)

    def test_s2_storage_failure_is_a_500_with_no_path_leak(
        self, client, alerts_file, state, monkeypatch
    ):
        def boom(path, rows):
            raise OSError(28, f"No space left on device: {path}")

        monkeypatch.setattr(server_module, "write_alert_rows", boom)
        resp = put(client, [CPU])
        assert resp.status_code == 500
        assert str(alerts_file.parent) not in resp.text
        (event,) = audit_events(state)
        assert event["detail"]["outcome"] == "error"
        assert str(alerts_file.parent) not in json.dumps(event)


# ── S3: valid PUT ────────────────────────────────────────────────────────


class TestValidPut:
    def test_s3_rewrites_the_file_and_answers_the_stored_rows(
        self, client, alerts_file
    ):
        resp = put(client, [CPU, DISK, NET])
        assert resp.status_code == 200
        body = resp.json()
        assert body["path"] == str(alerts_file)
        assert body["issues"] == []
        assert [r["metric"] for r in body["rows"]] == ["cpu", "disk", "net_rx"]
        # the answer is what a fresh GET reads back
        assert client.get("/load/alerts").json() == body
        assert stat.S_IMODE(alerts_file.stat().st_mode) == 0o600
        assert leftovers(alerts_file.parent) == []

    def test_s3_alert_store_serves_the_new_rows_without_a_restart(
        self, app, client, config_dir, alerts_file
    ):
        alerts_file.write_text('[[alerts]]\nmetric = "cpu"\nthreshold = 50\n')
        independent = loadmon.AlertStore(config_dir)
        running = app.state.loadmon._alerts
        assert [r.threshold for r in independent.rows()] == [50.0]
        assert [r.threshold for r in running.rows()] == [50.0]  # caches primed

        assert put(client, [CPU, DISK]).status_code == 200

        for store in (independent, running):
            assert [(r.metric, r.threshold) for r in store.rows()] == [
                ("cpu", 90.0),
                ("disk", 85.0),
            ]

    def test_s3_empty_list_clears_the_thresholds(self, client, alerts_file):
        alerts_file.write_text(MIXED, encoding="utf-8")
        resp = put(client, [])
        assert resp.status_code == 200 and resp.json()["rows"] == []
        assert tomllib.loads(alerts_file.read_text("utf-8")).get("alerts", []) == []

    def test_s3_success_is_audited_with_device_count_and_outcome_only(
        self, client, state
    ):
        resp = put(client, [CPU, DISK])
        assert resp.status_code == 200
        (event,) = audit_events(state)
        assert event["detail"] == {"outcome": "written", "count": 2, "issues": 0}
        dumped = json.dumps(event)
        assert "/data" not in dumped and "load-alerts" not in dumped

    def test_s3_audit_attributes_the_paired_device(
        self, tmp_path, monkeypatch, config_dir, state
    ):
        app = make_app(tmp_path, monkeypatch, allow_any_host=False)
        client = TestClient(app, base_url=TSNET)
        store = pairing.PairingStore(state)
        status, outcome = store.claim(store.mint()["code"], "phone-7")
        assert status == "ok"
        resp = put(
            client,
            [CPU],
            headers={"Authorization": f"Bearer {outcome['token']}", "Origin": TSNET},
        )
        assert resp.status_code == 200
        (event,) = audit_events(state)
        assert event["device"] == "phone-7"


# ── S4: only [[alerts]] is regenerated (Q22) ─────────────────────────────


class TestRegeneration:
    def test_s4_regenerated_file_holds_only_the_documented_alerts_table(
        self, client, alerts_file
    ):
        alerts_file.write_text(
            "# my precious note\n[other]\nkeep = 1\n" + MIXED, encoding="utf-8"
        )
        assert put(client, [CPU]).status_code == 200
        text = alerts_file.read_text("utf-8")
        assert text.startswith("# Regenerated by Brain (PUT /load/alerts).")
        assert "not preserved" in text.splitlines()[1]
        assert "precious" not in text and "[other]" not in text
        assert set(tomllib.loads(text)) == {"alerts"}

    def test_s4_the_header_is_visible_in_the_get_free_round_trip(
        self, client, alerts_file
    ):
        assert put(client, [DISK]).status_code == 200
        first = alerts_file.read_bytes()
        assert put(client, client.get("/load/alerts").json()["rows"]).status_code == 200
        assert alerts_file.read_bytes() == first  # GET rows are valid PUT input


# ── S5: concurrency, last write wins ─────────────────────────────────────


class TestConcurrency:
    def test_s5_parallel_puts_leave_one_complete_valid_payload(
        self, app, alerts_file
    ):
        payloads = [[{"metric": "cpu", "threshold": 50 + n}] for n in range(12)]
        statuses = []
        barrier = threading.Barrier(len(payloads))

        def worker(rows):
            client = TestClient(app, base_url=LOOPBACK)
            barrier.wait()
            statuses.append(put(client, rows).status_code)

        threads = [threading.Thread(target=worker, args=(p,)) for p in payloads]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert statuses == [200] * len(payloads)
        final = loadmon.read_alert_config(alerts_file)
        assert final.issues == ()
        assert [r.threshold for r in final.rows] in [[50.0 + n] for n in range(12)]
        assert leftovers(alerts_file.parent) == []

    def test_s5_cli_replace_racing_puts_never_corrupts_the_file(
        self, client, alerts_file
    ):
        alerts_file.write_text('[[alerts]]\nmetric = "ram"\nthreshold = 80\n')
        stop = threading.Event()
        seen_corrupt = []

        def cli_editor():
            n = 0
            while not stop.is_set():
                n += 1
                tmp = alerts_file.with_name("cli-edit.tmp")
                tmp.write_text(f'[[alerts]]\nmetric = "ram"\nthreshold = {60 + n % 30}\n')
                os.replace(tmp, alerts_file)

        def reader():
            while not stop.is_set():
                config = loadmon.read_alert_config(alerts_file)
                if config.issues:
                    seen_corrupt.append(config.issues)

        threads = [threading.Thread(target=cli_editor), threading.Thread(target=reader)]
        for t in threads:
            t.start()
        try:
            for n in range(25):
                assert put(client, [{"metric": "cpu", "threshold": 40 + n}]).status_code == 200
        finally:
            stop.set()
            for t in threads:
                t.join()
        assert seen_corrupt == []
        assert loadmon.read_alert_config(alerts_file).issues == ()

    def test_s5_last_write_wins_across_cli_and_put(self, client, alerts_file):
        assert put(client, [CPU]).status_code == 200
        alerts_file.write_text('[[alerts]]\nmetric = "ram"\nthreshold = 70\n')
        assert client.get("/load/alerts").json()["rows"][0]["metric"] == "ram"
        assert put(client, [DISK]).status_code == 200
        rows = client.get("/load/alerts").json()["rows"]
        assert [r["metric"] for r in rows] == ["disk"]


# ── write gate: PUT is a write, GET stays a read ─────────────────────────


def pair_device(state_dir, label="phone"):
    store = pairing.PairingStore(state_dir)
    status, outcome = store.claim(store.mint()["code"], label)
    assert status == "ok", outcome
    return outcome["token"]


class TestWriteGate:
    def make(self, tmp_path, monkeypatch, base_url):
        app = make_app(tmp_path, monkeypatch, allow_any_host=False)
        return TestClient(app, base_url=base_url)

    def test_unpaired_put_is_403_and_nothing_is_written(
        self, tmp_path, monkeypatch, config_dir, state, alerts_file
    ):
        client = self.make(tmp_path, monkeypatch, LOOPBACK)
        pair_device(state)  # enforcement is on once a device exists
        resp = put(client, [CPU])
        assert resp.status_code == 403
        assert not alerts_file.exists()
        assert audit_events(state) == []

    def test_remote_put_without_origin_is_403(
        self, tmp_path, monkeypatch, config_dir, state, alerts_file
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        token = pair_device(state)
        resp = put(client, [CPU], headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 403
        assert not alerts_file.exists()

    def test_cross_origin_put_is_refused(
        self, tmp_path, monkeypatch, config_dir, state, alerts_file
    ):
        client = self.make(tmp_path, monkeypatch, TSNET)
        token = pair_device(state)
        resp = put(
            client,
            [CPU],
            headers={
                "Authorization": f"Bearer {token}",
                "Origin": "https://evil.example",
            },
        )
        assert resp.status_code == 403
        assert not alerts_file.exists()

    def test_get_is_device_gated_like_every_read(
        self, tmp_path, monkeypatch, config_dir, state
    ):
        client = self.make(tmp_path, monkeypatch, LOOPBACK)
        pair_device(state)
        assert client.get("/load/alerts").status_code == 403


# ── characterization: the neighbours are untouched ───────────────────────


class TestExistingLoadRoutes:
    def test_load_snapshot_and_history_keep_their_shape(self, client):
        snap = client.get("/load")
        assert snap.status_code == 200 and "available" in snap.json()
        hist = client.get("/load/history")
        assert hist.status_code == 200
