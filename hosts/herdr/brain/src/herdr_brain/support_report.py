"""POST-13 Fase A (doc 13 §12): the locally composed support report.

A send that fails repeatedly in hands-free mode frustrates the call;
the report turns that frustration into actionable evidence without the
operator copying logs by hand. The composition happens here, in one
read-only surface:

- build stamp, generation timestamp, platform;
- a herd/pane status summary (statuses and ages — never transcript
  text);
- the pane's recent send receipts and their tracker state (errors
  included);
- the pane's recent audit events, read from the audit trail's tail.

Every section runs through ``secrets_mask`` (C1) BEFORE any truncation,
and the final markdown block is re-masked and capped on the way out.
Nothing is ever sent anywhere: the PWA (Fase B) shows the report for
the operator to copy into an issue manually. The route rides the
ordinary read gate (device-gated once pairing is enforced).
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .secrets_mask import mask_text, masking_enabled

# Caps applied AFTER masking (C1): the mask runs on full text first, so
# a cut can only ever remove placeholder bytes, never raw secret bytes
# (the sent-log precedent).
MAX_RECEIPTS = 10
MAX_AUDIT_EVENTS = 10
MAX_HERD_PANES = 20
MAX_REPORT_CHARS = 12_000
DETAIL_CHARS = 200
TITLE_CHARS = 80
AUDIT_TAIL_BYTES = 64 * 1024
TRUNCATED_SUFFIX = "…[truncated]"


def _mask_cut(text: str, limit: int = DETAIL_CHARS) -> str:
    """Masks first (C1), cuts second: a cut can never split a secret."""
    masked = mask_text(text or "")
    if len(masked) <= limit:
        return masked
    return masked[: limit - 1].rstrip() + "…"


def _platform_line() -> str:
    return f"{platform.platform()}; python {sys.version.split()[0]}"


def _json_text(value) -> str:
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def read_audit_events(
    path: Optional[Path],
    pane_id: Optional[str] = None,
    limit: int = MAX_AUDIT_EVENTS,
) -> list[dict]:
    """The audit trail's tail for one pane (or every pane), file order.

    Only the last ``AUDIT_TAIL_BYTES`` of the live file are considered —
    a bounded look, never a full read. Corrupt or cut-mid lines are
    skipped, never an error; a missing file is simply no events.
    """
    if path is None:
        return []
    try:
        size = path.stat().st_size
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            fh.seek(max(0, size - AUDIT_TAIL_BYTES))
            tail = fh.read()
    except OSError:
        return []
    events: list[dict] = []
    for line in tail.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if pane_id is not None and entry.get("pane_id") != pane_id:
            continue
        view = {
            "ts": entry.get("ts"),
            "action": entry.get("action"),
            "pane_id": entry.get("pane_id"),
        }
        if entry.get("device") is not None:
            view["device"] = entry.get("device")
        view["detail"] = _mask_cut(_json_text(entry.get("detail") or {}))
        events.append(view)
    return events[-limit:]


def _receipt_view(receipt: dict, send_tracker) -> dict:
    """One receipt, projected and masked. Hints are dropped on purpose:
    the report wants outcomes and errors, not screen echoes."""
    created = receipt.get("created_at")
    if isinstance(created, (int, float)):
        created = datetime.fromtimestamp(created, tz=timezone.utc).isoformat()
    view = {
        "id": receipt.get("id"),
        "outcome": receipt.get("outcome"),
        "created_at": created,
        "detail": _mask_cut(str(receipt.get("detail") or "")),
    }
    track = send_tracker.snapshot(receipt.get("id")) if send_tracker else None
    if track:
        track_view = {
            "state": track.get("state"),
            "elapsed_s": track.get("elapsed_s"),
            "stalled": bool(track.get("stalled")),
        }
        error = track.get("error")
        if error:
            track_view["error"] = _mask_cut(_json_text(error))
        view["track"] = track_view
    return view


def _herd_section(herd_fn: Optional[Callable[[], list]]) -> dict:
    """Herd status summary: identities and ages, no transcript text.

    The real ``tools.herd()`` never raises and already masks display
    metadata; the projection below additionally drops every text field
    (``last_turn``, ``cwd``, ``session_id``) so the report carries
    status only.
    """
    if herd_fn is None:
        return {"count": 0, "panes": []}
    try:
        herd = herd_fn() or []
    except Exception:  # noqa: BLE001 — the report never 500s on the herd
        return {"count": 0, "panes": [], "unavailable": "herd listing failed"}
    panes = []
    for entry in herd[:MAX_HERD_PANES]:
        pane = {
            "pane_id": entry.get("pane_id"),
            "agent": entry.get("agent"),
            "status": entry.get("agent_status"),
            "model": entry.get("model"),
            "last_turn_age_s": entry.get("last_turn_age_s"),
        }
        title = entry.get("title")
        if title:
            pane["title"] = _mask_cut(str(title), TITLE_CHARS)
        panes.append(pane)
    return {"count": len(panes), "panes": panes}


def _render_markdown(report: dict) -> str:
    """The copyable block, rendered from already-masked views only."""
    herd = report["herd"]
    pane_label = report["pane_id"] or "all panes"
    lines = [
        "# herdr-brain support report",
        "",
        f"- build: {report['build']}",
        f"- generated_at: {report['generated_at']}",
        f"- platform: {report['platform']}",
        f"- masking_active: {str(report['masking_active']).lower()}",
        f"- pane: {pane_label}",
        "",
        f"## Herd ({herd['count']} panes)",
    ]
    for pane in herd["panes"]:
        line = f"- `{pane['pane_id']}` {pane.get('agent')} — {pane.get('status')}"
        if pane.get("model"):
            line += f", model {pane['model']}"
        age = pane.get("last_turn_age_s")
        if isinstance(age, (int, float)):
            line += f", last turn {age:.0f}s ago"
        lines.append(line)
    if herd.get("unavailable"):
        lines.append(f"- herd unavailable: {herd['unavailable']}")
    receipts = report["pane"]["receipts"]
    lines += ["", f"## Receipts ({pane_label})"]
    if not receipts:
        lines.append("- (none recorded)")
    for receipt in receipts:
        line = (
            f"- {receipt.get('created_at') or '—'}"
            f" [{receipt.get('outcome')}] {receipt.get('detail')}"
        )
        track = receipt.get("track")
        if track:
            line += f" (track: {track.get('state')}"
            if track.get("error"):
                line += f", error: {track['error']}"
            line += ")"
        lines.append(line)
    events = report["pane"]["audit_events"]
    lines += ["", f"## Audit events ({pane_label})"]
    if not events:
        lines.append("- (none recorded)")
    for event in events:
        device = f" device={event['device']}" if event.get("device") else ""
        lines.append(
            f"- {event.get('ts')} {event.get('action')}{device} {event.get('detail')}"
        )
    return "\n".join(lines)


def build_support_report(
    pane_id: Optional[str] = None,
    *,
    build: str,
    receipt_store,
    send_tracker=None,
    audit_path: Optional[Path] = None,
    herd_fn: Optional[Callable[[], list]] = None,
    now: Optional[datetime] = None,
) -> dict:
    """Composes the whole support report; never raises.

    Sections degrade independently — a broken herd or store yields an
    empty/unavailable section, never a 500. ``masking_active`` reports
    the global opt-out state honestly: the report honors
    ``HERDR_BRAIN_SECRET_MASKING=off`` like every other brain surface,
    and says so in its own header.
    """
    receipts: list[dict] = []
    try:
        raw_receipts = receipt_store.list(pane_id)[:MAX_RECEIPTS]
    except Exception:  # noqa: BLE001 — a broken store cannot break the report
        raw_receipts = []
    receipts = [_receipt_view(r, send_tracker) for r in raw_receipts]
    report = {
        "pane_id": pane_id,
        "build": build,
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "platform": _platform_line(),
        "masking_active": masking_enabled(),
        "herd": _herd_section(herd_fn),
        "pane": {
            "receipts": receipts,
            "audit_events": read_audit_events(audit_path, pane_id),
        },
    }
    markdown = mask_text(_render_markdown(report))
    if len(markdown) > MAX_REPORT_CHARS:
        markdown = markdown[: MAX_REPORT_CHARS - len(TRUNCATED_SUFFIX)] + (
            TRUNCATED_SUFFIX
        )
    report["report_md"] = markdown
    return report
