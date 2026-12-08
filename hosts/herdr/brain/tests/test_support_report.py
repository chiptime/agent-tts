"""POST-13 Fase A: the support report (support_report.py + GET /support/report).

A locally composed, ready-to-copy problem report (doc 13 §12): build
stamp, herd/pane status, recent receipts and audit events for one pane
— every section masked by secrets_mask (C1) BEFORE truncating and the
final markdown re-masked and capped on the way out. Nothing ever leaves
the machine: the PWA (Fase B) will show it for the operator to paste
into an issue manually.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import herdr_brain.server as server_module
from fastapi.testclient import TestClient

from herdr_brain import access, pairing
from herdr_brain.config import Settings
from herdr_brain.support_report import (
    AUDIT_TAIL_BYTES,
    DETAIL_CHARS,
    MAX_RECEIPTS,
    MAX_REPORT_CHARS,
    build_support_report,
    read_audit_events,
)

from tests.conftest import SETTINGS_KWARGS

STATE_KEY = "state"
PEM = (
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEowSuperSecretMaterial\n"
    "more-line\n-----END RSA PRIVATE KEY-----"
)
PROVIDER_KEY = "sk-ant-api03-ABCDEF0123456789abcdefGHIJ"
NOW = datetime(2026, 12, 8, 3, 0, 0, tzinfo=timezone.utc)


# ── stubs: duck-typed seams the report composes from ────────────────────────


class StubReceiptStore:
    """Hands out RAW (unmasked) receipts on purpose: the report must
    carry its own masking layer (C1) regardless of what the real store
    already masked at record time."""

    def __init__(self, receipts: list[dict]):
        self._receipts = receipts

    def list(self, pane_id=None):
        return [r for r in self._receipts if pane_id in (None, r.get("pane_id"))]


class StubTracker:
    def __init__(self, tracks: dict):
        self._tracks = tracks

    def snapshot(self, receipt_id):
        return self._tracks.get(receipt_id)


def audit_file(tmp_path: Path, entries: list[dict], raw_junk: str = "") -> Path:
    path = tmp_path / "audit.log"
    lines = [json.dumps(entry) for entry in entries]
    path.write_text("\n".join(lines) + ("\n" + raw_junk if raw_junk else "\n"),
                    encoding="utf-8")
    return path


# ── unit: build_support_report ──────────────────────────────────────────────


class TestReportShape:
    def test_header_fields_and_top_level_keys(self):
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=StubReceiptStore([]), now=NOW
        )
        assert report["pane_id"] == "w1:p2"
        assert report["build"] == "abc1234"
        assert report["generated_at"] == NOW.isoformat()
        assert "python" in report["platform"]
        assert report["masking_active"] is True
        assert report["herd"] == {"count": 0, "panes": []}
        assert report["pane"] == {"receipts": [], "audit_events": []}
        assert report["report_md"].startswith("# herdr-brain support report")
        assert set(report.keys()) == {
            "pane_id", "build", "generated_at", "platform", "masking_active",
            "herd", "pane", "report_md",
        }


class TestReportMaskingC1:
    def test_masks_raw_pem_before_truncating_receipt_detail(self):
        # C1 order: the PEM sits BEYOND the 200-char detail cut, so a
        # truncate-first implementation would keep its raw header.
        # Mask-then-cut keeps zero secret bytes.
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "error",
             "detail": "fallo " + "x" * 300 + PEM},
        ])
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=store, now=NOW
        )
        detail = report["pane"]["receipts"][0]["detail"]
        assert "BEGIN" not in detail
        assert "MIIEowSuperSecretMaterial" not in detail
        assert len(detail) <= DETAIL_CHARS

    def test_provider_key_inside_the_cut_becomes_placeholder(self):
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "error",
             "detail": f"token {PROVIDER_KEY} reventó el envío"},
        ])
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=store, now=NOW
        )
        detail = report["pane"]["receipts"][0]["detail"]
        assert PROVIDER_KEY not in detail
        assert "sk-ant-…[masked]" in detail
        assert "reventó el envío" in detail

    def test_provider_key_in_audit_detail_is_masked(self, tmp_path):
        audit = audit_file(tmp_path, [
            {"ts": NOW.isoformat(), "action": "pane.reply",
             "pane_id": "w1:p2", "detail": {"token": PROVIDER_KEY}},
        ])
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=StubReceiptStore([]),
            audit_path=audit, now=NOW,
        )
        blob = json.dumps(report["pane"]["audit_events"])
        assert PROVIDER_KEY not in blob

    def test_report_md_is_remasked_and_capped(self):
        store = StubReceiptStore(
            [{"id": "r1", "pane_id": "w1:p2", "outcome": "error",
              "detail": f"token {PROVIDER_KEY} reventó"}]
            + [
                {"id": f"r{i}", "pane_id": "w1:p2", "outcome": "error",
                 "detail": "ruido " + "y" * 400}
                for i in range(2, 40)
            ]
        )
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=store, now=NOW
        )
        md = report["report_md"]
        assert len(md) <= MAX_REPORT_CHARS
        assert PROVIDER_KEY not in md

    def test_tracker_error_is_masked(self):
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "error", "detail": ""},
        ])
        tracker = StubTracker({
            "r1": {"state": "failed", "elapsed_s": 3.2,
                   "error": {"kind": "screen", "text": PROVIDER_KEY}},
        })
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=store,
            send_tracker=tracker, now=NOW,
        )
        blob = json.dumps(report["pane"]["receipts"])
        assert PROVIDER_KEY not in blob
        assert report["pane"]["receipts"][0]["track"]["state"] == "failed"

    def test_multiline_pem_in_audit_line_never_leaks(self, tmp_path):
        audit = audit_file(tmp_path, [
            {"ts": NOW.isoformat(), "action": "pane.reply", "pane_id": "w1:p2",
             "detail": {"pasted": PEM}},
        ])
        report = build_support_report(
            "w1:p2", build="abc1234", receipt_store=StubReceiptStore([]),
            audit_path=audit, now=NOW,
        )
        blob = json.dumps(report)
        assert "BEGIN" not in blob
        assert "MIIEowSuperSecretMaterial" not in blob


class TestReportBounds:
    def test_receipts_are_bounded(self):
        store = StubReceiptStore([
            {"id": f"r{i}", "pane_id": "w1:p2", "outcome": "sent", "detail": ""}
            for i in range(30)
        ])
        report = build_support_report(
            "w1:p2", build="b", receipt_store=store, now=NOW
        )
        assert len(report["pane"]["receipts"]) == MAX_RECEIPTS

    def test_audit_events_are_bounded(self, tmp_path):
        entries = [
            {"ts": NOW.isoformat(), "action": f"a{i}", "pane_id": "w1:p2",
             "detail": {}}
            for i in range(25)
        ]
        audit = audit_file(tmp_path, entries)
        events = read_audit_events(audit, "w1:p2")
        assert len(events) == 10
        assert events[-1]["action"] == "a24"  # newest kept, file order

    def test_herd_panes_are_bounded(self):
        herd = [
            {"pane_id": f"w{i}:p1", "agent": "opencode",
             "agent_status": "working"}
            for i in range(30)
        ]
        report = build_support_report(
            None, build="b", receipt_store=StubReceiptStore([]),
            herd_fn=lambda: herd, now=NOW,
        )
        assert report["herd"]["count"] == 20

    def test_giant_audit_tail_is_not_read_whole(self, tmp_path):
        audit = tmp_path / "audit.log"
        audit.write_text(
            "z" * (AUDIT_TAIL_BYTES + 4096) + "\n"
            + json.dumps({"ts": NOW.isoformat(), "action": "tail",
                          "pane_id": "w1:p2", "detail": {}}) + "\n",
            encoding="utf-8",
        )
        events = read_audit_events(audit, "w1:p2")
        assert [e["action"] for e in events] == ["tail"]


class TestReportSections:
    def test_herd_summary_carries_no_transcript_text(self):
        herd = [{
            "pane_id": "w1:p2", "agent": "opencode", "agent_status": "working",
            "title": "título del pane", "cwd": "/home/x/secret-project",
            "session_id": "sess-123", "model": "glm-5",
            "last_turn": {"role": "user", "text": PROVIDER_KEY},
            "last_turn_age_s": 12.5, "focused": True,
        }]
        report = build_support_report(
            None, build="b", receipt_store=StubReceiptStore([]),
            herd_fn=lambda: herd, now=NOW,
        )
        pane = report["herd"]["panes"][0]
        assert set(pane.keys()) == {
            "pane_id", "agent", "status", "model", "title", "last_turn_age_s",
        }
        blob = json.dumps(report)
        assert PROVIDER_KEY not in blob
        assert "/home/x/secret-project" not in blob
        assert "sess-123" not in blob

    def test_audit_tail_filters_pane_and_keeps_file_order(self, tmp_path):
        audit = audit_file(tmp_path, [
            {"ts": NOW.isoformat(), "action": "a1", "pane_id": "w1:p2",
             "detail": {}},
            {"ts": NOW.isoformat(), "action": "a2", "pane_id": "w1:p3",
             "detail": {}},
            {"ts": NOW.isoformat(), "action": "a3", "pane_id": "w1:p2",
             "detail": {}, "device": "phone"},
        ], raw_junk="not json at all")
        events = read_audit_events(audit, "w1:p2")
        assert [e["action"] for e in events] == ["a1", "a3"]
        assert events[1]["device"] == "phone"

    def test_audit_with_no_pane_lists_every_event(self, tmp_path):
        audit = audit_file(tmp_path, [
            {"ts": NOW.isoformat(), "action": "a1", "pane_id": "w1:p2",
             "detail": {}},
            {"ts": NOW.isoformat(), "action": "a2", "pane_id": "w1:p3",
             "detail": {}},
        ])
        events = read_audit_events(audit, None)
        assert [e["action"] for e in events] == ["a1", "a2"]

    def test_missing_audit_file_yields_no_events(self, tmp_path):
        assert read_audit_events(tmp_path / "nope.log", "w1:p2") == []

    def test_receipt_created_at_epoch_becomes_iso(self):
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "sent",
             "detail": "", "created_at": 1765153200.0},
        ])
        report = build_support_report(
            "w1:p2", build="b", receipt_store=store, now=NOW
        )
        assert report["pane"]["receipts"][0]["created_at"].endswith("+00:00")


class TestReportDefaults:
    def test_unknown_pane_keeps_empty_sections(self):
        report = build_support_report(
            "w9:p9", build="b", receipt_store=StubReceiptStore([]),
            herd_fn=lambda: [], now=NOW,
        )
        assert report["pane"]["receipts"] == []
        assert report["pane"]["audit_events"] == []
        assert report["herd"]["panes"] == []

    def test_no_pane_reports_every_receipt_and_all_herd(self):
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "sent", "detail": ""},
            {"id": "r2", "pane_id": "w1:p3", "outcome": "error", "detail": ""},
        ])
        herd = [{"pane_id": "w1:p2", "agent": "opencode",
                 "agent_status": "working"}]
        report = build_support_report(
            None, build="b", receipt_store=store, herd_fn=lambda: herd, now=NOW
        )
        assert len(report["pane"]["receipts"]) == 2
        assert report["herd"]["panes"][0]["pane_id"] == "w1:p2"

    def test_masking_opt_out_is_reported_not_forced(self, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_SECRET_MASKING", "off")
        store = StubReceiptStore([
            {"id": "r1", "pane_id": "w1:p2", "outcome": "error", "detail": PEM},
        ])
        report = build_support_report(
            "w1:p2", build="b", receipt_store=store, now=NOW
        )
        assert report["masking_active"] is False

    def test_herd_failure_never_raises(self):
        def boom():
            raise RuntimeError("herd down")

        report = build_support_report(
            None, build="b", receipt_store=StubReceiptStore([]),
            herd_fn=boom, now=NOW,
        )
        assert "unavailable" in report["herd"]
        assert report["herd"]["panes"] == []

    def test_receipt_store_failure_never_raises(self):
        class BoomStore:
            def list(self, pane_id=None):
                raise RuntimeError("store down")

        report = build_support_report(
            "w1:p2", build="b", receipt_store=BoomStore(), now=NOW
        )
        assert report["pane"]["receipts"] == []


# ── API: the route ──────────────────────────────────────────────────────────


class ReportTools:
    """Minimal BrainTools double: only what boot and /support/report touch."""

    def __init__(self):
        self.herd_value: list = []

    def herd(self):
        return self.herd_value


def make_client(tmp_path: Path, monkeypatch, tools: ReportTools | None = None):
    tools = tools or ReportTools()
    monkeypatch.setattr(server_module, "BrainTools", lambda cfg: tools)
    settings = Settings(**{
        **SETTINGS_KWARGS,
        "state_dir": str(tmp_path / STATE_KEY),
        "audio_dir": str(tmp_path / "audio"),
    })
    app = server_module.create_app(settings=settings)
    return TestClient(app), tools


class TestSupportReportRoute:
    def test_open_before_any_pairing_material(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.get("/support/report")
        assert resp.status_code == 200

    def test_device_gated_once_pairing_is_enforced(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        minted = pairing.PairingStore(tmp_path / STATE_KEY).mint()
        resp = client.post("/pair", json={"code": minted["code"], "label": "phone"})
        assert resp.status_code == 200
        token = resp.json()["token"]
        # Pairing is now enforced: an unpaired read is refused...
        refused = client.get("/support/report")
        assert refused.status_code == 403
        assert refused.json()["detail"] == access.DEVICE_NOT_PAIRED
        # ...and the paired device reads.
        allowed = client.get(
            "/support/report", headers={"Authorization": f"Bearer {token}"}
        )
        assert allowed.status_code == 200

    def test_report_shape_and_pane_query(self, tmp_path, monkeypatch):
        tools = ReportTools()
        tools.herd_value = [{"pane_id": "w1:p2", "agent": "opencode",
                             "agent_status": "working", "model": "glm-5"}]
        client, _tools = make_client(tmp_path, monkeypatch, tools)
        body = client.get("/support/report?pane_id=w1:p2").json()
        assert body["pane_id"] == "w1:p2"
        assert body["build"]
        assert body["masking_active"] is True
        assert body["herd"]["panes"][0]["pane_id"] == "w1:p2"
        assert body["pane"]["receipts"] == []
        assert isinstance(body["report_md"], str)
        assert "# herdr-brain support report" in body["report_md"]

    def test_overlong_pane_id_is_rejected(self, tmp_path, monkeypatch):
        client, _tools = make_client(tmp_path, monkeypatch)
        resp = client.get("/support/report?pane_id=" + "w" * 200)
        assert resp.status_code == 422
