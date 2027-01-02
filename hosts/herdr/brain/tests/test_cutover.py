"""Cutover tooling (S8, doc 11 — the code part).

The live cutover (taking 443, uninstalling the other panel) is the
operator's; this unit pins the code halves:

* ``GET /pane/{id}`` — the deep-link compat route: a 302 to
  ``/?pane_id=<id>`` so an already-configured tts-plugin «Open Web»
  button keeps working against the brain.
* ``serve``/``unserve`` — PRINT (never run) the exact ``tailscale
  serve`` commands, for the 8443 coexistence port or the root 443,
  with a warning when recorded ``tailscale serve status --json`` shows
  ANOTHER service owning the root.
* ``qr`` — the PWA URL and, under it, a QR code of exactly that URL,
  encoded by the standard library alone (``ops_qr``) and drawn with
  half-height blocks; without a remote URL the verb still fails
  honestly.
* ``logs`` — tail the daemon log with ``-n``/``-f``.
* the launchd plist template + installer under deploy/ (never executed
  by the repo).
"""

from __future__ import annotations

import json
import os
import plistlib
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from herdr_brain import front_door
from herdr_brain import ops_cli
from herdr_brain.config import Settings
from herdr_brain.server import create_app

from tests.conftest import SETTINGS_KWARGS
from tests.test_ops_qr import decode_qr, parse_rendered

# ── GET /pane/{pane_id}: the deep-link compat redirect ──────────────────────


class FakeTTS:
    def __call__(self, settings, text, out_path):
        out_path.write_bytes(b"ID3-fake")
        return out_path


@pytest.fixture
def client(tmp_path, monkeypatch):
    from tests.test_call_context import FakeReplayTools, FakeGatedLLM

    class ToolsWithPaneInfo(FakeReplayTools):
        def pane_info(self, pane_id):
            return None

    monkeypatch.setattr("herdr_brain.server.BrainTools", ToolsWithPaneInfo)
    app = create_app(
        settings=Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(tmp_path / "state"),
            "audio_dir": str(tmp_path / "audio"),
        }),
        llm_factory=lambda _cfg, _tools: FakeGatedLLM(),
        tts_renderer=FakeTTS(),
    )
    return TestClient(app)


class TestPaneDeepLink:
    def test_redirects_to_the_pwa_shell_with_the_pane_preselected(self, client):
        resp = client.get("/pane/w1:p2", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"] == "/?pane_id=w1%3Ap2"

    def test_special_characters_are_percent_encoded(self, client):
        resp = client.get("/pane/a%20b", follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"] == "/?pane_id=a%20b"

    def test_the_existing_pane_routes_are_not_captured(self, client):
        # Two-segment GET routes registered before the compat route keep
        # answering themselves (never a 302 to the shell).
        assert client.get("/pane/receipts").status_code == 200
        resp = client.get("/pane/permission", params={"pane_id": "w1:p9"})
        assert resp.status_code != 302

    def test_the_route_is_read_classified(self):
        from herdr_brain import access

        assert access.classify("GET", "/pane/w1:p2") == "read"


# ── serve / unserve: printed, never run ─────────────────────────────────────


class TestServeVerbs:
    def test_serve_prints_the_coexistence_command(self, tmp_path, capsys):
        exit_code = ops_cli.main(
            ["serve"],
            env={"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --bg --https=8443 http://127.0.0.1:8741" in out

    def test_serve_root_prints_the_root_command(self, tmp_path, capsys):
        exit_code = ops_cli.main(
            ["serve", "--root"],
            env={"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --bg http://127.0.0.1:8741" in out

    def test_serve_warns_when_another_service_owns_443(self, tmp_path, capsys):
        status = tmp_path / "status.json"
        status.write_text(
            '{"Port": 443, "Proxy": {"443": {"Targets": '
            '[{"Proxy": "http://127.0.0.1:8787"}]}}}'
        )
        exit_code = ops_cli.main(
            ["serve", "--root", "--serve-status", str(status)],
            env={
                "HERDR_BRAIN_PORT": "8741",
                "HERDR_BRAIN_STATE_DIR": str(tmp_path),
            },
        )
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "another service owns the HTTPS root port" in captured.out + captured.err

    def test_serve_reports_when_the_root_is_already_ours(self, tmp_path, capsys):
        status = tmp_path / "status.json"
        status.write_text(
            '{"Port": 443, "Proxy": {"443": {"Targets": '
            '[{"Proxy": "http://127.0.0.1:8741"}]}}}'
        )
        exit_code = ops_cli.main(
            ["serve", "--root", "--serve-status", str(status)],
            env={
                "HERDR_BRAIN_PORT": "8741",
                "HERDR_BRAIN_STATE_DIR": str(tmp_path),
            },
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "already points at this brain" in out

    def test_unserve_prints_the_exact_unset_commands(self, tmp_path, capsys):
        env = {"HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        assert ops_cli.main(["unserve"], env=env) == 0
        out = capsys.readouterr().out
        assert "tailscale serve --https=8443 off" in out
        assert ops_cli.main(["unserve", "--root"], env=env) == 0
        out = capsys.readouterr().out
        assert "tailscale serve --https=443 off" in out
        assert "(this unsets only the root HTTPS 443 mapping for the brain)" in out

    def test_serve_never_executes_anything(self, tmp_path, monkeypatch):
        # PN-41 hardened diagnostic: if an exec is ever recorded here, the
        # failure message carries the FULL argv, kwargs, cwd and the
        # caller's stack per call — the recorded path alone (pytest's
        # truncated repr, e.g. `/tmp/herd…vira` on run 49314126582) is not
        # enough to name the culprit thread.
        calls = []

        def _record(*args, **kwargs):
            calls.append((args, kwargs, os.getcwd(), "".join(traceback.format_stack())))
            return None

        monkeypatch.setattr(subprocess, "run", _record)
        env = {"HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        ops_cli.main(["serve"], env=env)
        ops_cli.main(["unserve", "--root"], env=env)
        assert calls == [], (
            "a subprocess.run leaked into the serve/unserve window "
            f"(full argv, kwargs, cwd, caller stack per call): {calls!r}"
        )


class TestSuiteAnnouncementRenderGuard:
    """PN-41 phantom-exec guard (S2 test isolation).

    ``create_app`` starts a ``DaemonWatcher`` daemon thread whose renderer
    is ``tts_renderer or render_mp3`` (server.py:1581, 2086-2089). On a
    host without a live herdr-tts daemon (the CI runner), that thread's
    first poll — 10 seconds after boot (tts_daemon.py:46,143) — warns that
    the daemon is down and RENDERS the warning through the real global
    ``subprocess.run`` (tts.py:226-228, argv ``[tts_bin, --render-text,
    out, text, --voice, elvira, --rate, +0%]``) asynchronously, in
    whichever test is running then. ``test_serve_never_executes_anything``
    recorded exactly such a stray spawn on CI (run 49314126582, argv head
    ``/tmp/herdr-brain-test-tts/...``, tail ``elvira``). The suite's
    per-test hook therefore replaces ``herdr_brain.server.render_mp3``
    with a sandbox double producing the stub's byte-identical MP3 without
    spawning anything.
    """

    def test_the_hook_swaps_the_default_announcement_renderer(self):
        import herdr_brain.server as server_module
        import herdr_brain.tts as tts_module

        assert server_module.render_mp3 is not tts_module.render_mp3

    def test_the_sandbox_renderer_writes_the_stub_contract_without_spawning(
        self, tmp_path, monkeypatch
    ):
        calls = []
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
        import herdr_brain.server as server_module

        settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(tmp_path / "state"),
            "audio_dir": str(tmp_path / "audio"),
        })
        out = tmp_path / "audio" / "ann-sandbox.mp3"
        assert server_module.render_mp3(settings, "aviso de prueba", out) == out
        assert out.read_bytes() == b"ID3-stub-mp3"
        assert calls == []

    def test_the_sandbox_renderer_keeps_the_missing_backend_honest(
        self, tmp_path
    ):
        """TestTtsBackendContract's degradation contract: no CLI at
        tts_bin → the SAME TTSError the real render raises, never a
        phantom render."""
        import herdr_brain.server as server_module
        from herdr_brain.tts import TTSError

        settings = Settings(**{
            **SETTINGS_KWARGS,
            "state_dir": str(tmp_path / "state"),
            "audio_dir": str(tmp_path / "audio"),
            "tts_bin": str(tmp_path / "nowhere-tts" / "bin" / "herdr-tts"),
        })
        with pytest.raises(TTSError, match="herdr-tts"):
            server_module.render_mp3(settings, "aviso", tmp_path / "x.mp3")


# ── serve records what it published (PN-16 S2) ──────────────────────────────


class TestServeRecord:
    def test_serve_writes_the_front_door_record_after_printing(
        self, tmp_path, capsys
    ):
        env = {"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        exit_code = ops_cli.main(["serve"], env=env)
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --bg --https=8443 http://127.0.0.1:8741" in out
        record_path = tmp_path / "front-door.json"
        assert record_path.is_file()
        assert record_path.stat().st_mode & 0o777 == 0o600
        entry = json.loads(record_path.read_text(encoding="utf-8"))
        assert entry["command"] == (
            "tailscale serve --bg --https=8443 http://127.0.0.1:8741"
        )
        assert entry["target"] == "http://127.0.0.1:8741"
        assert entry["target_port"] == 8741
        assert entry["port"] == 8443
        assert entry["root"] is False
        assert entry["url"] == ""  # nothing configured, nothing probed
        assert entry["ts"]  # a timestamp is present
        assert set(entry) == set(front_door.RECORD_FIELDS)  # non-secret facts only

    def test_serve_root_record_carries_the_root_port(self, tmp_path, capsys):
        env = {"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        assert ops_cli.main(["serve", "--root"], env=env) == 0
        entry = json.loads(
            (tmp_path / "front-door.json").read_text(encoding="utf-8")
        )
        assert entry["root"] is True
        assert entry["port"] == 443
        assert entry["command"] == "tailscale serve --bg http://127.0.0.1:8741"

    def test_a_later_serve_replaces_the_record(self, tmp_path):
        env = {"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        assert ops_cli.main(["serve"], env=env) == 0
        assert ops_cli.main(["serve", "--https=9999"], env=env) == 0
        entry = json.loads(
            (tmp_path / "front-door.json").read_text(encoding="utf-8")
        )
        assert entry["port"] == 9999
        assert len(list(tmp_path.glob("*"))) == 1  # no temp litter

    def test_serve_records_the_url_resolved_from_a_serve_status(
        self, tmp_path, capsys
    ):
        status = tmp_path / "status.json"
        status.write_text(
            '{"Web": {"node.tail.ts.net:443": {"Handlers": '
            '{"/": {"Proxy": "http://127.0.0.1:8741"}}}}}'
        )
        env = {"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        assert ops_cli.main(["serve", "--serve-status", str(status)], env=env) == 0
        entry = json.loads(
            (tmp_path / "front-door.json").read_text(encoding="utf-8")
        )
        assert entry["url"] == "https://node.tail.ts.net"

    def test_serve_still_exits_0_when_the_record_cannot_be_written(
        self, tmp_path, capsys, monkeypatch
    ):
        def boom(_state_dir, _entry):
            raise OSError("disk full")

        monkeypatch.setattr(front_door, "save", boom)
        env = {"HERDR_BRAIN_PORT": "8741", "HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        exit_code = ops_cli.main(["serve"], env=env)
        captured = capsys.readouterr()
        assert exit_code == 0
        assert "could not record" in captured.err
        assert "tailscale serve --bg --https=8443" in captured.out


# ── unserve only removes what is yours (PN-16 S3) ───────────────────────────


class TestUnserveOwnership:
    def _record(self, tmp_path, target="http://127.0.0.1:8741", port=8443,
                root=False):
        front_door.save(tmp_path, {
            "version": 1,
            "target": target,
            "target_port": 8741,
            "port": port,
            "root": root,
            "url": "",
            "ts": "2026-12-13T09:00:00+00:00",
            "command": f"tailscale serve --bg --https={port} {target}",
        })

    @staticmethod
    def _status(tmp_path, host_port, proxy):
        status = tmp_path / "status.json"
        status.write_text(json.dumps({
            "Web": {host_port: {"Handlers": {"/": {"Proxy": proxy}}}}
        }))
        return str(status)

    def test_matching_mapping_prints_the_off_command_as_today(
        self, tmp_path, capsys
    ):
        self._record(tmp_path)
        status = self._status(tmp_path, "node.tail.ts.net:8443",
                              "http://127.0.0.1:8741")
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", status],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --https=8443 off" in out
        assert "ownership verified" in out

    def test_a_foreign_mapping_is_refused_naming_it(self, tmp_path, capsys):
        self._record(tmp_path)
        status = self._status(tmp_path, "node.tail.ts.net:8443",
                              "http://127.0.0.1:8787")
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", status],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "http://127.0.0.1:8787" in captured.err
        assert "refus" in captured.err
        assert "tailscale serve --https=8443 off" not in captured.out

    def test_root_compares_the_443_mapping(self, tmp_path, capsys):
        self._record(tmp_path, port=443, root=True)
        status = self._status(tmp_path, "node.tail.ts.net:443",
                              "http://127.0.0.1:8787")
        exit_code = ops_cli.main(
            ["unserve", "--root", "--serve-status", status],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "http://127.0.0.1:8787" in captured.err

    def test_with_status_but_no_record_it_states_ownership_cannot_be_proven(
        self, tmp_path, capsys
    ):
        status = self._status(tmp_path, "node.tail.ts.net:8443",
                              "http://127.0.0.1:8741")
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", status],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --https=8443 off" in out  # today's output
        assert "ownership cannot be proven" in out

    def test_without_status_it_behaves_as_today_plus_the_statement(
        self, tmp_path, capsys
    ):
        self._record(tmp_path)  # a record alone proves nothing
        exit_code = ops_cli.main(
            ["unserve"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --https=8443 off" in out
        assert "ownership cannot be proven" in out

    def test_nothing_live_on_the_port_still_prints_the_command(
        self, tmp_path, capsys
    ):
        self._record(tmp_path)
        status = self._status(tmp_path, "node.tail.ts.net:9999",
                              "http://127.0.0.1:8741")
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", status],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "tailscale serve --https=8443 off" in out
        assert "no live mapping on port 8443" in out

    def test_an_unreadable_serve_status_file_fails(self, tmp_path, capsys):
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", str(tmp_path / "missing.json")],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "cannot read the serve status file" in captured.err

    # ── fail-closed shapes (lead correction, S3): an entry the tool
    #    cannot read must never earn the off command. ──

    def test_an_unreadable_target_shape_refuses_root(self, tmp_path, capsys):
        self._record(tmp_path, port=443, root=True)
        status = tmp_path / "status.json"
        status.write_text(
            '{"Web":{"other.ts.net:443":{"Proxy":"http://127.0.0.1:9999"}}}'
        )
        exit_code = ops_cli.main(
            ["unserve", "--root", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "cannot be read" in captured.err
        assert "ownership cannot be proven" in captured.err
        assert "tailscale serve --https=443 off" not in captured.out

    def test_an_unreadable_target_shape_refuses_https(self, tmp_path, capsys):
        self._record(tmp_path)
        status = tmp_path / "status.json"
        status.write_text(
            '{"Web":{"other.ts.net:8443":{"Proxy":"http://127.0.0.1:9999"}}}'
        )
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "cannot be read" in captured.err
        assert "tailscale serve --https=8443 off" not in captured.out

    def test_an_entry_without_a_readable_target_refuses_root(
        self, tmp_path, capsys
    ):
        self._record(tmp_path, port=443, root=True)
        status = tmp_path / "status.json"
        status.write_text(
            '{"TCP":{"443":{"HTTPS":true}},'
            '"Web":{"other.ts.net:443":{"HTTPS":true}}}'
        )
        exit_code = ops_cli.main(
            ["unserve", "--root", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "a mapping exists on port 443" in captured.err
        assert "ownership cannot be proven" in captured.err
        assert "tailscale serve --https=443 off" not in captured.out

    def test_an_entry_without_a_readable_target_refuses_https(
        self, tmp_path, capsys
    ):
        self._record(tmp_path)
        status = tmp_path / "status.json"
        status.write_text(
            '{"TCP":{"8443":{"HTTPS":true}},'
            '"Web":{"other.ts.net:8443":{"HTTPS":true}}}'
        )
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "a mapping exists on port 8443" in captured.err
        assert "tailscale serve --https=8443 off" not in captured.out

    def test_an_unparseable_status_refuses_root(self, tmp_path, capsys):
        self._record(tmp_path, port=443, root=True)
        status = tmp_path / "status.json"
        status.write_text("not json")
        exit_code = ops_cli.main(
            ["unserve", "--root", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "could not read the recorded" in captured.err
        assert "ownership cannot be proven" in captured.err
        assert "tailscale serve status --json" in captured.err  # the re-run hint
        assert "tailscale serve --https=443 off" not in captured.out

    def test_an_unparseable_status_refuses_https(self, tmp_path, capsys):
        self._record(tmp_path)
        status = tmp_path / "status.json"
        status.write_text("not json")
        exit_code = ops_cli.main(
            ["unserve", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "could not read the recorded" in captured.err
        assert "tailscale serve --https=8443 off" not in captured.out

    def test_the_real_wire_shape_with_a_readable_target_still_verifies_root(
        self, tmp_path, capsys
    ):
        self._record(tmp_path, port=443, root=True)
        status = tmp_path / "status.json"
        status.write_text(
            '{"TCP":{"443":{"HTTPS":true}},'
            '"Web":{"node.ts.net:443":{"Handlers":'
            '{"/":{"Proxy":"http://127.0.0.1:8741"}}}}}'
        )
        exit_code = ops_cli.main(
            ["unserve", "--root", "--serve-status", str(status)],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert "ownership verified" in out
        assert "tailscale serve --https=443 off" in out


# ── qr ──────────────────────────────────────────────────────────────────────


QR_URL = "https://node.tail.ts.net:8443/"


def _no_tailscale(environ, status=None):
    """The URL resolver's tailscale fallback: never run the real binary."""
    return ""


def _qr_of(out: str) -> str:
    """The QR under the URL line of the verb's output."""
    url_line, newline, qr = out.partition("\n")
    assert newline == "\n" and url_line.startswith("PWA URL: ")
    return qr.rstrip("\n")


def _matrix_of(qr: str) -> list[list[bool]]:
    # Two module rows per rendered line, plus the eight quiet-zone rows.
    return parse_rendered(qr, 2 * len(qr.split("\n")) - 9)


class TestQrVerb:
    def test_prints_the_public_url_and_a_scannable_qr(self, capsys):
        exit_code = ops_cli.main(["qr"], env={"HERDR_BRAIN_REMOTE_URL": QR_URL})
        out = capsys.readouterr().out
        assert exit_code == 0
        assert out.startswith(f"PWA URL: {QR_URL}\n")
        qr = _qr_of(out)
        assert set(qr) <= {"\u2580", "\u2584", "\u2588", " ", "\n"}
        assert {"\u2580", "\u2584", "\u2588"} <= set(qr)  # a drawn matrix

    def test_the_qr_carries_exactly_the_resolved_url_and_nothing_else(self, capsys):
        ops_cli.main(["qr"], env={"HERDR_BRAIN_REMOTE_URL": QR_URL})
        assert decode_qr(_matrix_of(_qr_of(capsys.readouterr().out))) == QR_URL

    def test_piped_output_is_plain_blocks(self, capsys):
        # capsys stands in for a pipe: no escape codes, nothing forced
        ops_cli.main(["qr"], env={"HERDR_BRAIN_REMOTE_URL": QR_URL})
        assert "\x1b" not in capsys.readouterr().out

    def test_on_a_terminal_the_qr_is_forced_black_on_white(self, capsys, monkeypatch):
        monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
        ops_cli.main(["qr"], env={"HERDR_BRAIN_REMOTE_URL": QR_URL})
        out = capsys.readouterr().out
        assert out.startswith(f"PWA URL: {QR_URL}\n")  # the URL line stays plain
        for line in _qr_of(out).split("\n"):
            assert line.startswith("\x1b[30;107m") and line.endswith("\x1b[0m")
        assert decode_qr(_matrix_of(_qr_of(out))) == QR_URL

    def test_qr_autodiscovers_from_tailscale_serve_status(self, tmp_path, capsys):
        status = tmp_path / "status.json"
        status.write_text(
            '{"Web": {"node.tail.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8741"}}}}}'
        )
        exit_code = ops_cli.main(
            ["qr", "--serve-status", str(status)],
            env={"HERDR_BRAIN_PORT": "8741"},
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert out.startswith("PWA URL: https://node.tail.ts.net\n")
        assert decode_qr(_matrix_of(_qr_of(out))) == "https://node.tail.ts.net"

    def test_without_a_remote_url_it_says_so(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
        exit_code = ops_cli.main(["qr"], env={})
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "remote URL" in captured.err
        assert captured.out == ""  # nothing to scan when there is no URL

    def test_an_unreadable_serve_status_file_fails_without_a_qr(
        self, tmp_path, capsys, monkeypatch
    ):
        monkeypatch.setattr(ops_cli, "_tailscale_serve_url", _no_tailscale)
        exit_code = ops_cli.main(
            ["qr", "--serve-status", str(tmp_path / "missing.json")], env={}
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "cannot read the serve status file" in captured.err
        assert "remote URL" in captured.err
        assert captured.out == ""

    def test_a_url_too_long_for_any_qr_fails_honestly(self, capsys):
        url = "https://node.tail.ts.net/" + "x" * 2400
        exit_code = ops_cli.main(["qr"], env={"HERDR_BRAIN_REMOTE_URL": url})
        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out == f"PWA URL: {url}\n"  # still copyable
        assert "do not fit" in captured.err
        assert "\u2588" not in captured.out


class TestQrHelpAndDocs:
    """The help texts describe the verb; the note that said no QR is
    printed is gone (PN-03 S4)."""

    ROOT = Path(__file__).parent.parent  # hosts/herdr/brain

    def test_usage_describes_the_qr(self):
        line = next(
            text for text in ops_cli.USAGE.splitlines() if text.strip().startswith("qr")
        )
        assert "QR" in line

    def test_the_module_docstring_describes_the_qr(self):
        assert "QR code" in ops_cli.__doc__
        assert "does not carry" not in ops_cli.__doc__

    def test_launcher_help_describes_the_qr(self):
        text = (self.ROOT / "bin" / "herdr-brain").read_text(encoding="utf-8")
        line = next(entry for entry in text.splitlines() if '"  qr ' in entry)
        assert "QR" in line

    def test_readme_cli_block_describes_the_qr_and_dropped_the_old_note(self):
        text = (self.ROOT / "README.md").read_text(encoding="utf-8")
        assert "rather than an ASCII QR" not in text
        assert "qrencode" not in text
        line = next(entry for entry in text.splitlines() if entry.startswith("bin/herdr-brain qr "))
        assert "QR" in line


# ── logs ────────────────────────────────────────────────────────────────────


class TestLogsVerb:
    def _log(self, tmp_path) -> Path:
        state = tmp_path / "state"
        state.mkdir(parents=True)
        log = state / "server.log"
        log.write_text("".join(f"line-{i}\n" for i in range(1, 101)))
        return log

    def test_tail_prints_the_last_n_lines(self, tmp_path, capsys):
        self._log(tmp_path)
        exit_code = ops_cli.main(
            ["logs", "-n", "5"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path / "state")}
        )
        out = capsys.readouterr().out.splitlines()
        assert exit_code == 0
        assert out == [f"line-{i}" for i in range(96, 101)]

    def test_default_tail_is_20_lines(self, tmp_path, capsys):
        self._log(tmp_path)
        exit_code = ops_cli.main(
            ["logs"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path / "state")}
        )
        out = capsys.readouterr().out.splitlines()
        assert exit_code == 0
        assert len(out) == 20 and out[0] == "line-81"

    def test_missing_log_is_an_honest_error(self, tmp_path, capsys):
        exit_code = ops_cli.main(
            ["logs"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path / "nowhere")}
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "server.log" in captured.err

    def test_follow_streams_appended_lines_and_stops(self, tmp_path, capsys):
        log = self._log(tmp_path)
        # The follow loop stops after the injected sleeper ran twice.
        state = {"n": 0}

        def fake_sleep(_s):
            state["n"] += 1
            if state["n"] == 1:
                with log.open("a") as handle:
                    handle.write("line-101\n")
            if state["n"] >= 2:
                raise KeyboardInterrupt

        exit_code = ops_cli.main(
            ["logs", "-n", "1", "-f"],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path / "state")},
            _sleep=fake_sleep,
        )
        out = capsys.readouterr().out.splitlines()
        assert exit_code == 0
        assert "line-100" in out and "line-101" in out


# ── deploy: the launchd template (never executed) ───────────────────────────


# Documented launchd top-level keys (Apple launchd.plist(5)). Anything
# outside this set is silently ignored by launchd — the bug PN-16 S1
# fixes (`EnvironmentVariablesFile` is not a launchd key).
LAUNCHD_DOCUMENTED_KEYS = {
    "Label",
    "ProgramArguments",
    "WorkingDirectory",
    "EnvironmentVariables",
    "RunAtLoad",
    "KeepAlive",
    "ThrottleInterval",
    "StandardOutPath",
    "StandardErrorPath",
}


class TestLaunchdDeploy:
    TEMPLATE = Path(__file__).resolve().parents[1] / "deploy" / "herdr-brain.plist.template"
    BRAIN_ROOT = Path(__file__).resolve().parents[1]

    @staticmethod
    def _scratch_install_root(tmp_path: Path) -> Path:
        """A scratch brain root the installer can serve without a real `.venv`.

        The installer derives everything from its own location: `INSTALL_DIR`
        is the parent of the deploy directory and its interpreter is
        `<INSTALL_DIR>/.venv/bin/python`. Copying the deploy pair into a
        scratch root and standing up an executable interpreter there makes
        the two install-script tests hermetic (PN-27 S1): they pass on a
        runner that never created a `.venv` (CI installs the brain's deps
        into the runner Python with pip) and in a developer checkout that
        has one. The stand-in execs the real interpreter, so the script
        may even run `$PYTHON` without breaking hermeticity.
        """
        root = tmp_path / "brain-root"
        deploy = root / "deploy"
        deploy.mkdir(parents=True)
        for name in ("install-launchd.sh", "herdr-brain.plist.template"):
            shutil.copy(TestLaunchdDeploy.BRAIN_ROOT / "deploy" / name, deploy / name)
        venv_bin = root / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        python = venv_bin / "python"
        python.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
        python.chmod(0o755)
        return root

    @staticmethod
    def _render(
        text: str,
        env_file: str = "/Users/op/.config/herdr-brain/env",
        python: str = "/opt/brain/.venv/bin/python",
        state_dir: str = "/Users/op/.local/state/herdr-brain",
    ) -> str:
        return (
            text.replace("@INSTALL_DIR@", "/opt/brain")
            .replace("@PYTHON@", python)
            .replace("@PORT@", "8741")
            .replace("@HERDR_BIN@", "/usr/bin/herdr")
            .replace("@TTS_HOME@", "/opt/tts")
            .replace("@ENV_FILE@", env_file)
            .replace("@STATE_DIR@", state_dir)
        )

    def test_plist_template_parses_and_mirrors_the_systemd_unit(self):
        rendered = self._render(self.TEMPLATE.read_text(encoding="utf-8"))
        plist = plistlib.loads(rendered.encode("utf-8"))
        assert plist["KeepAlive"] is True
        assert plist["RunAtLoad"] is True
        # The env-file sourcing wrapper (PN-16 S1): sh -c '...; exec
        # <python> -m herdr_brain.server'.
        argv = plist["ProgramArguments"]
        assert argv[0].endswith("sh") and "-c" in argv
        command = argv[argv.index("-c") + 1]
        assert "exec /opt/brain/.venv/bin/python -m herdr_brain.server" in command
        env = plist["EnvironmentVariables"]
        assert env["HERDR_BRAIN_PORT"] == "8741"
        assert env["HERDR_BIN"] == "/usr/bin/herdr"

    def test_plist_uses_only_documented_launchd_keys(self):
        rendered = self._render(self.TEMPLATE.read_text(encoding="utf-8"))
        plist = plistlib.loads(rendered.encode("utf-8"))
        assert "EnvironmentVariablesFile" not in plist  # the launchd-unknown key
        assert set(plist) <= LAUNCHD_DOCUMENTED_KEYS

    def test_the_env_file_path_travels_inside_environment_variables(self):
        rendered = self._render(self.TEMPLATE.read_text(encoding="utf-8"))
        plist = plistlib.loads(rendered.encode("utf-8"))
        assert (
            plist["EnvironmentVariables"]["HERDR_BRAIN_ENV_FILE"]
            == "/Users/op/.config/herdr-brain/env"
        )

    def test_wrapper_passes_env_file_variables_to_the_started_process(
        self, tmp_path
    ):
        env_file = tmp_path / "env"
        env_file.write_text("PN16_MARKER=visible\n", encoding="utf-8")
        fake_python = tmp_path / "fake-python"
        fake_python.write_text(
            '#!/bin/sh\nprintf \'%s\' "$PN16_MARKER"\n', encoding="utf-8"
        )
        fake_python.chmod(0o755)
        rendered = self._render(
            self.TEMPLATE.read_text(encoding="utf-8"),
            env_file=str(env_file),
            python=str(fake_python),
        )
        plist = plistlib.loads(rendered.encode("utf-8"))
        argv = plist["ProgramArguments"]
        assert argv[0].endswith("sh") and "-c" in argv  # the sourcing wrapper
        proc = subprocess.run(
            argv,
            env=dict(plist["EnvironmentVariables"]),
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        assert proc.stdout == "visible"

    def test_plist_carries_no_secret_value(self, tmp_path):
        secret = "sk-super-secret-model-key-value"
        env_file = tmp_path / "env"
        env_file.write_text(
            f"HERDR_BRAIN_MODEL_KEY={secret}\n", encoding="utf-8"
        )
        rendered = self._render(
            self.TEMPLATE.read_text(encoding="utf-8"), env_file=str(env_file)
        )
        assert secret not in rendered  # only the env file PATH is rendered
        plist = plistlib.loads(rendered.encode("utf-8"))
        assert secret not in str(plist)

    def test_install_script_enforces_env_file_and_plist_permissions(
        self, tmp_path
    ):
        root = self._scratch_install_root(tmp_path)
        script = root / "deploy" / "install-launchd.sh"
        home = tmp_path / "home"
        state = tmp_path / "state"
        env_file = tmp_path / "operator-env"
        env_file.write_text("HERDR_BRAIN_PORT=8741\n", encoding="utf-8")
        env_file.chmod(0o644)  # wrong on purpose: the installer must fix it
        proc = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "HOME": str(home),
                "XDG_STATE_HOME": str(state),
                "HERDR_BRAIN_ENV_FILE": str(env_file),
            },
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        plist = home / "Library" / "LaunchAgents" / "dev.herdr.brain.plist"
        assert plist.is_file()
        assert (plist.stat().st_mode & 0o777) == 0o644  # set explicitly
        assert (env_file.stat().st_mode & 0o777) == 0o600  # kept private

    def test_install_script_warns_when_the_env_file_is_missing(self, tmp_path):
        root = self._scratch_install_root(tmp_path)
        script = root / "deploy" / "install-launchd.sh"
        home = tmp_path / "home"
        state = tmp_path / "state"
        missing = tmp_path / "no-such-env"
        proc = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "HOME": str(home),
                "XDG_STATE_HOME": str(state),
                "HERDR_BRAIN_ENV_FILE": str(missing),
            },
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        assert "does not exist" in proc.stderr + proc.stdout

    def _run_installer(self, root: Path, tmp_path: Path, **extra):
        """Runs the real installer against a scratch HOME; returns the
        completed process and the plist path it should have written."""
        home = tmp_path / "home"
        proc = subprocess.run(
            ["bash", str(root / "deploy" / "install-launchd.sh")],
            capture_output=True,
            text=True,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(home),
                "XDG_STATE_HOME": str(tmp_path / "state"),
                **extra,
            },
            timeout=30,
        )
        return proc, home / "Library" / "LaunchAgents" / "dev.herdr.brain.plist"

    def test_the_model_key_reaches_the_process_the_installed_plist_starts(
        self, tmp_path
    ):
        """EXT-3: installer output, not a hand render. The process gets only
        the environment launchd would build from the plist, and the key
        arrives from the operator's env file alone."""
        root = self._scratch_install_root(tmp_path)
        (root / ".venv" / "bin" / "python").write_text(
            '#!/bin/sh\nprintf "%s|%s|%s" "$GLM_API_KEY" "$HERDR_BRAIN_PORT" "$*"\n'
        )
        env_file = tmp_path / "operator-env"
        env_file.write_text("GLM_API_KEY=fake-key.for-test\n", encoding="utf-8")
        proc, plist_path = self._run_installer(
            root, tmp_path, HERDR_BRAIN_ENV_FILE=str(env_file)
        )
        assert proc.returncode == 0, proc.stderr
        raw = plist_path.read_bytes()
        plist = plistlib.loads(raw)
        assert set(plist) <= LAUNCHD_DOCUMENTED_KEYS
        assert all(
            isinstance(value, str)
            for value in plist["EnvironmentVariables"].values()
        )
        assert b"fake-key.for-test" not in raw
        assert "fake-key.for-test" not in proc.stdout + proc.stderr
        assert "GLM_API_KEY" not in proc.stderr  # nothing to warn about
        started = subprocess.run(
            plist["ProgramArguments"],
            env=dict(plist["EnvironmentVariables"]),
            cwd=plist["WorkingDirectory"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        assert started.stdout == "fake-key.for-test|8741|-m herdr_brain.server"

    @pytest.mark.parametrize(
        "content",
        [
            "HERDR_BRAIN_PORT=8741\n",
            "GLM_API_KEY=\n",
            "#GLM_API_KEY=x\n",
            'GLM_API_KEY=""\n',
            "GLM_API_KEY=''\n",
            "GLM_API_KEY=\r\n",
        ],
    )
    def test_install_script_warns_when_the_env_file_has_no_model_key(
        self, tmp_path, content
    ):
        root = self._scratch_install_root(tmp_path)
        env_file = tmp_path / "operator-env"
        env_file.write_text(content, encoding="utf-8")
        proc, plist_path = self._run_installer(
            root, tmp_path, HERDR_BRAIN_ENV_FILE=str(env_file)
        )
        assert proc.returncode == 0, proc.stderr
        assert "WARNING: no GLM_API_KEY" in proc.stderr
        assert plist_path.is_file()  # a warning, as in deploy/install.sh

    @pytest.mark.parametrize(
        ("variable", "value"),
        [
            ("HERDR_TTS_HOME", "/opt/tts & more"),
            ("HERDR_TTS_HOME", "/opt/a&b"),
            ("HERDR_BIN", "/opt/a|b/herdr"),
            ("HERDR_BIN", "/opt/<herdr>"),
            ("HERDR_BRAIN_PORT", "87a41"),
        ],
    )
    def test_install_script_refuses_values_the_plist_cannot_carry(
        self, tmp_path, variable, value
    ):
        """`&`, `|` and `\\` are sed syntax, `<`/`&` are XML syntax and
        whitespace splits the sh wrapper: each one used to produce a
        silently wrong or unparseable plist."""
        root = self._scratch_install_root(tmp_path)
        env_file = tmp_path / "operator-env"
        env_file.write_text("GLM_API_KEY=fake\n", encoding="utf-8")
        env_file.chmod(0o644)
        proc, plist_path = self._run_installer(
            root, tmp_path, HERDR_BRAIN_ENV_FILE=str(env_file), **{variable: value}
        )
        assert proc.returncode == 1
        assert "ERROR" in proc.stderr and value in proc.stderr
        assert not plist_path.exists()
        assert (env_file.stat().st_mode & 0o777) == 0o644  # nothing touched

    def test_install_script_refuses_an_install_root_with_a_space(self, tmp_path):
        root = self._scratch_install_root(tmp_path / "with space")
        proc, plist_path = self._run_installer(root, tmp_path)
        assert proc.returncode == 1
        assert "INSTALL_DIR" in proc.stderr
        assert not plist_path.exists()

    def test_install_script_refuses_a_template_with_an_unknown_token(
        self, tmp_path
    ):
        root = self._scratch_install_root(tmp_path)
        template = root / "deploy" / "herdr-brain.plist.template"
        template.write_text(
            template.read_text().replace("@HERDR_BIN@", "@NOT_A_TOKEN@")
        )
        proc, plist_path = self._run_installer(root, tmp_path)
        assert proc.returncode == 1
        assert "@NOT_A_TOKEN@" in proc.stderr
        assert not plist_path.exists()

    def test_install_script_is_bash_clean_and_never_runs_here(self):
        script = Path(__file__).resolve().parents[1] / "deploy" / "install-launchd.sh"
        result = subprocess.run(
            ["bash", "-n", str(script)], capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr


# ── help text and docs describe the new behavior (PN-16 S5) ─────────────────


class TestCutoverHelpAndDocs:
    ROOT = Path(__file__).parent.parent  # hosts/herdr/brain

    def test_usage_describes_the_record_and_the_ownership_check(self):
        assert "front-door.json" in ops_cli.USAGE
        assert "refuses" in ops_cli.USAGE  # unserve's ownership rule

    def test_the_unserve_usage_shows_the_serve_status_flag(self):
        line = next(
            text for text in ops_cli.USAGE.splitlines()
            if text.strip().startswith("unserve")
        )
        assert "--serve-status" in line

    def test_launcher_help_describes_the_record_and_ownership(self):
        text = (self.ROOT / "bin" / "herdr-brain").read_text(encoding="utf-8")
        assert "front-door.json" in text
        unserve_line = next(
            line for line in text.splitlines() if '"  unserve' in line
        )
        assert "own" in unserve_line or "ownership" in unserve_line

    def test_readme_cli_block_describes_the_record_and_ownership(self):
        text = (self.ROOT / "README.md").read_text(encoding="utf-8")
        assert "front-door.json" in text
        assert "refuses" in text  # the unserve ownership rule
        assert "approval-url" in text and "web-url" in text  # doctor rows


# ── PN-02 S3: `herdr-brain audit tail` ───────────────────────────────────────


class TestAuditTailVerb:
    def _trail(self, tmp_path, entries):
        import json

        path = tmp_path / "audit.log"
        path.write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries),
            encoding="utf-8",
        )
        return path

    def _entry(self, action, device=None, n=0):
        entry = {"ts": f"2026-12-11T12:00:{n:02d}+00:00", "action": action}
        if device:
            entry["device"] = device
        entry["detail"] = {"k": n}
        return entry

    def test_tail_prints_the_last_n_lines(self, tmp_path, capsys):
        self._trail(tmp_path, [self._entry("pane.reply", n=i) for i in range(30)])
        exit_code = ops_cli.main(
            ["audit", "tail", "-n", "5"],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out.splitlines()
        assert exit_code == 0
        assert len(out) == 5
        import json

        assert json.loads(out[-1])["detail"]["k"] == 29

    def test_tail_masks_lines_persisted_before_the_fix(self, tmp_path, capsys):
        import json

        key = "sk-ant-api03-A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
        self._trail(
            tmp_path,
            [
                {
                    "ts": "t",
                    "action": "pane.reply",
                    "detail": {"text": f"key: {key}"},
                }
            ],
        )
        exit_code = ops_cli.main(
            ["audit", "tail"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)}
        )
        out = capsys.readouterr().out
        assert exit_code == 0
        assert key not in out
        assert "[masked]" in out

    def test_tail_filters_by_action_and_device(self, tmp_path, capsys):
        entries = (
            [self._entry("device.revoke", device="phone", n=1)]
            + [self._entry("pair.mint", n=2)]
            + [self._entry("device.revoke", device="pad", n=3)]
        )
        self._trail(tmp_path, entries)
        exit_code = ops_cli.main(
            ["audit", "tail", "--action", "device.revoke", "--device", "phone"],
            env={"HERDR_BRAIN_STATE_DIR": str(tmp_path)},
        )
        out = capsys.readouterr().out.splitlines()
        assert exit_code == 0
        assert len(out) == 1
        import json

        assert json.loads(out[0])["detail"]["k"] == 1

    def test_missing_trail_is_an_honest_error(self, tmp_path, capsys):
        exit_code = ops_cli.main(
            ["audit", "tail"], env={"HERDR_BRAIN_STATE_DIR": str(tmp_path / "nope")}
        )
        captured = capsys.readouterr()
        assert exit_code == 1
        assert "audit.log" in captured.err

    def test_audit_requires_a_subverb(self, capsys):
        exit_code = ops_cli.main(["audit"], env={})
        assert exit_code == 2
