"""POST-14: the sent-line log (``sent_log.py`` + ``GET/DELETE /sent``).

One JSONL line per line successfully sent to a pane (doc 13 §13), with
the line masked by ``secrets_mask`` BEFORE persisting or truncating
(C1), a 0600 file rotated audit-style with exactly one ``.1``
generation, 7-day retention with a lazy purge, and the HTTP surface:
a pairing-gated read and a write-gated, audited wipe. Deliberately
separated from ``audit.log``: audit previews who-did-what; the sent
log keeps the operator's actual line.
"""

from __future__ import annotations

import errno
import json
import shlex
import stat
from pathlib import Path

import herdr_brain.sent_log as sent_log_module
import herdr_brain.server as server_module
from fastapi.testclient import TestClient

from herdr_brain import access, pairing
from herdr_brain.config import Settings
from herdr_brain.operator_config import OperatorConfig
from herdr_brain.sent_log import DEFAULT_RETENTION_DAYS, SentLog

from tests.conftest import SETTINGS_KWARGS

STATE_KEY = "state"

PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEowSuperSecretMaterial\n"
    "more-line\n-----END RSA PRIVATE KEY-----"
)
PROVIDER_KEY = "sk-ant-api03-ABCDEF0123456789abcdefGHIJ"


# ── unit: SentLog ────────────────────────────────────────────────────────────


def make_log(tmp_path: Path, **kwargs) -> SentLog:
    return SentLog(tmp_path / STATE_KEY / "sent.jsonl", **kwargs)


def raw_text(tmp_path: Path) -> str:
    path = tmp_path / STATE_KEY / "sent.jsonl"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def entries(tmp_path: Path) -> list[dict]:
    out = []
    for line in raw_text(tmp_path).splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


class TestSentLogRecord:
    def test_masks_before_truncating_multiline_pem(self, tmp_path):
        # C1 order: the PEM sits BEYOND the 2000-char cut, so a
        # truncate-first implementation would keep its raw header.
        # Mask-then-cut keeps zero secret bytes (the placeholder
        # itself may be cut away with the tail — that is fine).
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "x" * 2500 + PEM + "tail")
        raw = raw_text(tmp_path)
        assert "BEGIN" not in raw
        assert "MIIEowSuperSecretMaterial" not in raw
        assert "END" not in raw

    def test_multiline_pem_inside_the_cut_survives_as_placeholder(
        self, tmp_path
    ):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, f"clave:\n{PEM}\nfin")
        entry = entries(tmp_path)[0]
        assert "[masked:private-key]" in entry["line"]
        assert "\n" not in entry["line"]  # JSONL: one physical line
        assert "MIIEowSuperSecretMaterial" not in raw_text(tmp_path)

    def test_masks_provider_keys_and_keeps_hint(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, f"usa este token {PROVIDER_KEY} gracias")
        entry = entries(tmp_path)[0]
        assert PROVIDER_KEY not in raw_text(tmp_path)
        assert "sk-ant-…[masked]" in entry["line"]
        assert "usa este token" in entry["line"]

    def test_fixed_field_order_and_device_omitted_when_absent(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "hola")
        entry = entries(tmp_path)[0]
        assert list(entry.keys()) == ["ts", "kind", "pane_id", "line"]
        assert entry["kind"] == "reply"
        assert entry["pane_id"] == "w1:p2"
        assert entry["line"] == "hola"
        assert entry["ts"].endswith("+00:00")

    def test_device_field_present_when_attributed(self, tmp_path):
        log = make_log(tmp_path)
        log.record("keys", "w1:p2", "phone", "enter")
        entry = entries(tmp_path)[0]
        assert list(entry.keys()) == ["ts", "kind", "pane_id", "device", "line"]
        assert entry["device"] == "phone"

    def test_line_cap_is_2000_chars_ellipsis_included(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "y" * 5000)
        entry = entries(tmp_path)[0]
        assert len(entry["line"]) <= 2000

    def test_file_is_0600_and_dir_is_0700(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "hola")
        path = tmp_path / STATE_KEY / "sent.jsonl"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE((tmp_path / STATE_KEY).stat().st_mode) == 0o700

    def test_retightens_a_loose_preexisting_file(self, tmp_path):
        path = tmp_path / STATE_KEY / "sent.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text("", encoding="utf-8")
        path.chmod(0o644)
        log = SentLog(path)
        log.record("reply", "w1:p2", None, "hola")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_record_never_raises_on_enospc(self, tmp_path, monkeypatch):
        log = make_log(tmp_path)

        def boom(fd, data):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(sent_log_module.os, "write", boom)
        log.record("reply", "w1:p2", None, "hola")  # must not raise

    def test_record_never_raises_on_format_garbage(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, None)  # not a string: never raises


class TestSentLogRotation:
    def test_rotates_to_exactly_one_generation(self, tmp_path):
        log = make_log(tmp_path, max_bytes=300)
        for index in range(6):
            log.record("reply", "w1:p2", None, f"line {index} " + "z" * 60)
        live = tmp_path / STATE_KEY / "sent.jsonl"
        first = tmp_path / STATE_KEY / "sent.jsonl.1"
        assert first.exists()
        assert not (tmp_path / STATE_KEY / "sent.jsonl.2").exists()
        assert live.exists()
        # Every line anywhere stays parseable JSON.
        for path in (live, first):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    json.loads(line)


class TestSentLogRetention:
    DAY = 24 * 3600

    def test_purge_drops_lines_older_than_the_window(self, tmp_path):
        now = {"t": 1_000_000.0}
        log = make_log(tmp_path, clock=lambda: now["t"])
        log.record("reply", "w1:p2", None, "old line")
        now["t"] += 6 * self.DAY
        log.record("reply", "w1:p2", None, "newer line")
        # 7d minus one second after the NEWER line: the older one is
        # far past the window, the newer one is still inside it.
        now["t"] += 7 * self.DAY - 1.0
        found = log.read()
        assert [entry["line"] for entry in found] == ["newer line"]
        assert [entry["line"] for entry in entries(tmp_path)] == ["newer line"]

    def test_purge_keeps_everything_inside_the_window(self, tmp_path):
        now = {"t": 1_000_000.0}
        log = make_log(tmp_path, clock=lambda: now["t"])
        log.record("reply", "w1:p2", None, "young line")
        now["t"] += 7 * self.DAY - 60.0
        log.read()
        assert [entry["line"] for entry in entries(tmp_path)] == ["young line"]

    def test_default_window_is_seven_days(self):
        assert DEFAULT_RETENTION_DAYS == 7


class TestSentLogRead:
    def test_newest_first_with_limit(self, tmp_path):
        log = make_log(tmp_path)
        for index in range(5):
            log.record("reply", "w1:p2", None, f"line {index}")
        found = log.read(limit=3)
        assert [entry["line"] for entry in found] == ["line 4", "line 3", "line 2"]

    def test_pane_filter(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "to two")
        log.record("reply", "w1:p3", None, "to three")
        found = log.read(pane_id="w1:p3")
        assert [entry["line"] for entry in found] == ["to three"]

    def test_skips_corrupt_lines(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "valid one")
        path = tmp_path / STATE_KEY / "sent.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("not json at all\n")
            fh.write('{"ts": "broken"\n')
        log.record("reply", "w1:p2", None, "valid two")
        found = log.read()
        assert [entry["line"] for entry in found] == ["valid two", "valid one"]


class TestSentLogDelete:
    def test_pane_filter_removes_only_that_pane(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "a1")
        log.record("reply", "w1:p2", None, "a2")
        log.record("reply", "w1:p3", None, "b1")
        removed = log.delete(pane_id="w1:p2")
        assert removed == 2
        assert [entry["line"] for entry in log.read()] == ["b1"]

    def test_total_wipe_includes_the_rotated_generation(self, tmp_path):
        log = make_log(tmp_path, max_bytes=300)
        for index in range(5):
            log.record("reply", "w1:p2", None, f"line {index} " + "z" * 60)
        first = tmp_path / STATE_KEY / "sent.jsonl.1"
        assert first.exists()
        on_disk = sum(
            1
            for path in (first, tmp_path / STATE_KEY / "sent.jsonl")
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        assert on_disk >= 1  # single-generation rotation drops the oldest
        removed = log.delete()
        assert removed == on_disk
        assert not (tmp_path / STATE_KEY / "sent.jsonl").exists()
        assert not first.exists()

    def test_delete_is_idempotent(self, tmp_path):
        log = make_log(tmp_path)
        log.record("reply", "w1:p2", None, "a1")
        assert log.delete() == 1
        assert log.delete() == 0

    def test_total_wipe_counts_every_line_on_disk(self, tmp_path):
        log = make_log(tmp_path, max_bytes=300)
        for index in range(5):
            log.record("reply", "w1:p2", None, f"line {index} " + "z" * 60)
        first = tmp_path / STATE_KEY / "sent.jsonl.1"
        live = tmp_path / STATE_KEY / "sent.jsonl"
        on_disk = sum(
            1
            for path in (first, live)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
        assert log.delete() == on_disk


# ── HTTP surface ─────────────────────────────────────────────────────────────


class SentTools:
    """BrainTools double: the pane-write paths this feature hooks."""

    def __init__(self, cfg=None):
        self.replies: list[tuple] = []
        self.key_sends: list[tuple] = []
        self.launches: list[tuple] = []
        self.sessions: list[dict] = []
        self.resumes: list[dict] = []
        self.dialog_answers: list[dict] = []
        self.pane_agent = {"w1:p2": "opencode", "w1:p3": "claude"}
        self.next_receipt: dict | None = None

    def status_payload(self):
        return {"active": False}

    def herd(self):
        return []

    def reply_to_pane(self, pane_id, text):
        self.replies.append((pane_id, text))
        if pane_id not in self.pane_agent:
            return {
                "outcome": "unknown_pane", "pane_id": pane_id,
                "detail": "pane not found",
            }
        return {"outcome": "delivered", "pane_id": pane_id, "detail": ""}

    def verified_reply_to_pane(self, pane_id, text, steer=False):
        self.replies.append((pane_id, text))
        if pane_id not in self.pane_agent:
            return {
                "outcome": "unknown_pane", "pane_id": pane_id,
                "detail": "pane not found", "receipt": None,
            }
        receipt = self.next_receipt
        self.next_receipt = None
        return {
            "outcome": "delivered", "pane_id": pane_id, "detail": "",
            "receipt": receipt,
        }

    def send_keys_to_pane(self, pane_id, keys, *, recipe=False, preset=False):
        self.key_sends.append((pane_id, list(keys)))
        return {"outcome": "sent", "pane_id": pane_id, "detail": ""}

    def answer_structured_dialog(self, pane_id, fingerprint, option=None,
                                 choices=None, text=None, model_name=None,
                                 provider_name=None):
        self.dialog_answers.append({
            "pane_id": pane_id, "fingerprint": fingerprint, "option": option,
            "choices": choices, "text": text,
        })
        return {"outcome": "answered", "label": "Sí, aplicar", "detail": ""}

    def pane_info(self, pane_id):
        if pane_id not in self.pane_agent:
            return None
        return {
            "pane_id": pane_id, "agent": self.pane_agent[pane_id],
            "session_id": None, "cwd": None,
        }

    def launch_operator_tab(self, label, cwd, command_line):
        self.launches.append((label, cwd, command_line))
        return {"tab_id": "t-1", "pane_id": "w9:p1"}

    def create_session(self, harness, title, task="", cwd="", workspace_id=None):
        self.sessions.append({
            "harness": harness, "title": title, "task": task, "cwd": cwd,
        })
        return "Panel creado: tab=t-1 pane=w3:p1 agente=x (claude)."

    def resume_session(self, harness, session_id, cwd="", title="",
                       workspace_id=None):
        self.resumes.append({"harness": harness, "session_id": session_id})
        return "Panel reanudado: tab=t-1 pane=w3:p1 claude sesión abc en /repo."

    def last_created(self):
        created = type("Created", (), {"pane_id": "w3:p1"})()
        return created


class _CreatedPane:
    pane_id = "w3:p1"


REPLIES_TOML = """
[[replies]]
label = "Sigue"
text = "continúa por favor"
"""

KEYS_TOML = """
[[keys]]
label = "Rechazar"
keys = ["left", "enter"]
"""

LAUNCHERS_TOML = """
[[launchers]]
label = "Repo shell"
argv = ["bash", "-lc", "echo listo"]
"""


def write_operator_config(directory: Path) -> OperatorConfig:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "quick-replies.toml").write_text(REPLIES_TOML)
    (directory / "keys.toml").write_text(KEYS_TOML)
    (directory / "launchers.toml").write_text(LAUNCHERS_TOML)
    return OperatorConfig(config_dir=directory)


def make_client(
    tmp_path: Path,
    monkeypatch,
    tools: SentTools | None = None,
    with_operator: bool = False,
    **settings_extra,
) -> tuple[TestClient, SentTools]:
    tools = tools or SentTools()
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    kwargs = {
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / STATE_KEY),
        "audio_dir": str(tmp_path / "audio"),
        **settings_extra,
    }
    settings = Settings(**kwargs)
    create_kwargs = {}
    if with_operator:
        create_kwargs["operator_config"] = write_operator_config(
            tmp_path / "operator"
        )
    app = server_module.create_app(settings=settings, **create_kwargs)
    return TestClient(app), tools


def sent_entries(tmp_path: Path) -> list[dict]:
    path = tmp_path / STATE_KEY / "sent.jsonl"
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def audit_lines(tmp_path: Path) -> list[dict]:
    path = tmp_path / STATE_KEY / "audit.log"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def roots_toml(*paths: Path) -> str:
    return "\n".join(f'[[roots]]\npath = "{path}"\n' for path in paths)


def make_session_client(tmp_path: Path, monkeypatch):
    """A client with operator roots for /session/new and /session/resume."""
    tools = SentTools()
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    root = tmp_path / "work"
    root.mkdir(parents=True, exist_ok=True)
    cfg_dir = tmp_path / "operator"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "roots.toml").write_text(roots_toml(root))
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / STATE_KEY),
        "audio_dir": str(tmp_path / "audio"),
    })
    app = server_module.create_app(
        settings=settings, operator_config=OperatorConfig(config_dir=cfg_dir)
    )
    return TestClient(app), tools, root


class TestSentRouteHooks:
    def test_pane_reply_success_is_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.post(
            "/pane/reply", json={"pane_id": "w1:p2", "text": "corre los tests"}
        )
        assert resp.status_code == 200
        lines = sent_entries(tmp_path)
        assert len(lines) == 1
        entry = lines[0]
        assert entry["kind"] == "reply"
        assert entry["pane_id"] == "w1:p2"
        assert entry["line"] == "corre los tests"
        assert "device" not in entry  # unpaired channel: omitted, not null
        assert entry["ts"]

    def test_pane_reply_to_a_draft_is_not_logged(self, tmp_path, monkeypatch):
        client, tools = make_client(tmp_path, monkeypatch)
        tools.next_receipt = {
            "outcome": "typed_not_submitted", "detail": "",
            "text_hint": "borrador", "line_hint": "",
        }
        resp = client.post(
            "/pane/reply", json={"pane_id": "w1:p2", "text": "borrador"}
        )
        assert resp.status_code == 200
        assert resp.json()["ok"] is False
        assert sent_entries(tmp_path) == []

    def test_failed_reply_is_not_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.post(
            "/pane/reply", json={"pane_id": "w1:zz", "text": "nada"}
        )
        assert resp.status_code == 404
        assert sent_entries(tmp_path) == []

    def test_pane_keys_success_is_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.post(
            "/pane/keys", json={"pane_id": "w1:p2", "keys": ["enter"]}
        )
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "keys"
        assert entry["line"] == "enter"

    def test_dialog_answer_with_text_is_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.post("/pane/dialog/answer", json={
            "pane_id": "w1:p2", "fingerprint": "fp1", "option": 1,
            "text": "respuesta libre",
        })
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "dialog"
        assert entry["line"] == "respuesta libre"

    def test_dialog_answer_without_text_logs_the_label(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.post("/pane/dialog/answer", json={
            "pane_id": "w1:p2", "fingerprint": "fp1", "option": 1,
        })
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "dialog"
        assert entry["line"] == "Sí, aplicar"

    def test_operator_preset_success_is_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(
            tmp_path, monkeypatch, with_operator=True
        )
        resp = client.post(
            "/operator/preset",
            json={"pane_id": "w1:p2", "id": "rechazar"},
        )
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "keys"
        assert entry["line"] == "left enter"

    def test_operator_launch_logs_the_executed_command_line(
        self, tmp_path, monkeypatch
    ):
        client, tools = make_client(tmp_path, monkeypatch, with_operator=True)
        resp = client.post("/operator/launch", json={"id": "repo-shell"})
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "launch"
        assert entry["pane_id"] == "w9:p1"
        assert entry["line"] == shlex.join(["bash", "-lc", "echo listo"])
        assert tools.launches == [
            ("Repo shell", None, shlex.join(["bash", "-lc", "echo listo"]))
        ]

    def test_failed_launch_is_not_logged(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch, with_operator=True)
        resp = client.post("/operator/launch", json={"id": "no-existe"})
        assert resp.status_code == 404
        assert sent_entries(tmp_path) == []

    def test_session_new_logs_the_task(self, tmp_path, monkeypatch):
        client, _tools, root = make_session_client(tmp_path, monkeypatch)
        resp = client.post("/session/new", json={
            "harness": "claude", "cwd": str(root), "task": "arregla el bug",
        })
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "session"
        assert entry["line"] == "arregla el bug"
        assert entry["pane_id"] == "w3:p1"

    def test_session_resume_logs_harness_and_session(self, tmp_path, monkeypatch):
        client, _tools, root = make_session_client(tmp_path, monkeypatch)
        monkeypatch.setattr(
            server_module, "resume_target",
            lambda harness, session_id: {"cwd": str(root), "title": "T"},
        )
        resp = client.post("/session/resume", json={
            "harness": "claude", "session_id": "abc",
        })
        assert resp.status_code == 200
        entry = sent_entries(tmp_path)[0]
        assert entry["kind"] == "session"
        assert entry["line"] == "claude abc"

    def test_masking_applies_to_route_lines_too(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        client.post("/pane/reply", json={
            "pane_id": "w1:p2", "text": f"token {PROVIDER_KEY}",
        })
        raw = raw_text(tmp_path)
        assert PROVIDER_KEY not in raw
        assert "sk-ant-…[masked]" in raw


class TestSentRoutes:
    def test_get_is_newest_first_with_limit_and_filter(
        self, tmp_path, monkeypatch
    ):
        client, _tools = make_client(tmp_path, monkeypatch)
        for index in range(4):
            client.post(
                "/pane/keys",
                json={"pane_id": "w1:p2", "keys": ["enter"]},
            )
        body = client.get("/sent", params={"limit": 2}).json()
        assert body["pane_id"] is None
        assert len(body["entries"]) == 2
        assert all(entry["kind"] == "keys" for entry in body["entries"])
        filtered = client.get(
            "/sent", params={"pane_id": "w1:p3", "limit": 10}
        ).json()
        assert filtered["entries"] == []

    def test_get_limit_is_clamped_not_rejected(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        for value in (0, -5, 501, 10_000):
            resp = client.get("/sent", params={"limit": value})
            assert resp.status_code == 200, f"limit {value} must clamp"

    def test_corrupt_row_never_hides_valid_entries(self, tmp_path):
        # A row that PARSES but carries a non-string line must not
        # survive a purge and must not break (or empty) a read.
        log = make_log(tmp_path)
        log.record("reply", "p", None, "valid")
        path = tmp_path / STATE_KEY / "sent.jsonl"
        ts = entries(tmp_path)[0]["ts"]
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": ts, "pane_id": "p", "line": 123}) + "\n")
        reopened = SentLog(path)  # fresh instance: first-use purge runs
        assert [row["line"] for row in reopened.read()] == ["valid"]
        assert len(path.read_text(encoding="utf-8").splitlines()) == 1

    def test_get_skips_corrupt_lines(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        client.post("/pane/keys", json={"pane_id": "w1:p2", "keys": ["enter"]})
        path = tmp_path / STATE_KEY / "sent.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("garbage line\n")
        body = client.get("/sent").json()
        assert len(body["entries"]) == 1

    def test_get_masks_again_on_the_way_out(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        client.post("/pane/reply", json={
            "pane_id": "w1:p2", "text": f"usa {PROVIDER_KEY}",
        })
        body = client.get("/sent").json()
        assert PROVIDER_KEY not in json.dumps(body)

    def test_get_is_a_classified_read(self):
        assert access.classify("GET", "/sent") == "read"

    def test_delete_is_a_classified_write(self):
        assert access.classify("DELETE", "/sent") == "write"
        assert access.classify("DELETE", "/sent/other") == "read"

    def test_delete_requires_the_write_gate(self, tmp_path, monkeypatch):
        # allow_any_host=False: "testserver" is not an allowed host, so
        # the write-level Host gate must refuse the DELETE.
        client, _tools = make_client(
            tmp_path, monkeypatch, allow_any_host=False
        )
        resp = client.delete("/sent")
        assert resp.status_code == 403
        assert resp.json()["detail"] == access.HOST_NOT_ALLOWED

    def test_delete_total_wipes_and_audits(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        client.post("/pane/keys", json={"pane_id": "w1:p2", "keys": ["enter"]})
        resp = client.delete("/sent")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "removed": 1}
        assert sent_entries(tmp_path) == []
        deletions = [
            line for line in audit_lines(tmp_path)
            if line["action"] == "sent.delete"
        ]
        assert len(deletions) == 1
        assert deletions[0]["detail"]["removed"] == 1
        assert "device" not in deletions[0]

    def test_delete_with_pane_filter_removes_only_that_pane(
        self, tmp_path, monkeypatch
    ):
        client, _tools = make_client(tmp_path, monkeypatch)
        client.post("/pane/keys", json={"pane_id": "w1:p2", "keys": ["enter"]})
        client.post("/pane/keys", json={"pane_id": "w1:p3", "keys": ["enter"]})
        resp = client.delete("/sent", params={"pane_id": "w1:p2"})
        assert resp.status_code == 200
        assert resp.json() == {"ok": True, "removed": 1}
        remaining = sent_entries(tmp_path)
        assert [entry["pane_id"] for entry in remaining] == ["w1:p3"]
        line = next(
            l for l in audit_lines(tmp_path) if l["action"] == "sent.delete"
        )
        assert line["pane_id"] == "w1:p2"

    def test_delete_is_idempotent_over_http(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        assert client.delete("/sent").json() == {"ok": True, "removed": 0}
        assert client.delete("/sent").json() == {"ok": True, "removed": 0}
        assert sent_entries(tmp_path) == []

    def test_get_is_device_gated_once_pairing_is_enforced(
        self, tmp_path, monkeypatch
    ):
        client, _tools = make_client(tmp_path, monkeypatch)
        minted = pairing.PairingStore(tmp_path / STATE_KEY).mint()
        resp = client.post(
            "/pair", json={"code": minted["code"], "label": "phone"}
        )
        assert resp.status_code == 200
        token = resp.json()["token"]
        # Pairing is now enforced: an unpaired read is refused...
        refused = client.get("/sent")
        assert refused.status_code == 403
        assert refused.json()["detail"] == access.DEVICE_NOT_PAIRED
        # ...and the paired device reads, attributed.
        client.post(
            "/pane/keys", json={"pane_id": "w1:p2", "keys": ["enter"]},
            headers={"Authorization": f"Bearer {token}"},
        )
        body = client.get(
            "/sent", headers={"Authorization": f"Bearer {token}"}
        ).json()
        assert body["entries"][0]["device"] == "phone"
