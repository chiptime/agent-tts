"""PN-02 S3: the audit trail's read side — tail, filter, mask-on-read.

The write side (``audit.AuditLog``) appends 0600 JSONL. ``audit_reader``
is the operator's window onto it: the last N lines, each re-masked on
read (lines persisted before PN-02 are unmasked and must never leak),
filtered by exact action and device. Reading changes nothing: no
permission change, no copy.
"""

from __future__ import annotations

import json

import pytest

from herdr_brain.audit_reader import DEFAULT_TAIL, entry_matches, parse_entry, tail

FAKE_KEY = "sk-ant-api03-A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


def _entry(action, device=None, n=0, detail=None):
    entry = {"ts": f"2026-12-11T12:00:{n:02d}+00:00", "action": action}
    if device:
        entry["device"] = device
    entry["detail"] = detail if detail is not None else {"k": n}
    return entry


def _write(path, entries, extra_lines=()):
    lines = [json.dumps(e, ensure_ascii=False) for e in entries] + list(extra_lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_tail_prints_the_last_n_lines_in_file_order(tmp_path):
    path = tmp_path / "audit.log"
    _write(path, [_entry("pane.reply", n=i) for i in range(30)])
    out = tail(path, 5)
    assert [json.loads(line)["detail"]["k"] for line in out] == [25, 26, 27, 28, 29]


def test_tail_default_is_20_lines(tmp_path):
    path = tmp_path / "audit.log"
    _write(path, [_entry("pane.reply", n=i) for i in range(25)])
    out = tail(path, DEFAULT_TAIL)
    assert len(out) == 20
    assert json.loads(out[0])["detail"]["k"] == 5


def test_tail_masks_on_read(tmp_path):
    """A line persisted before PN-02 carries the secret raw; the reader
    masks it for display without touching the file."""
    path = tmp_path / "audit.log"
    raw = json.dumps(
        _entry("pane.reply", n=1, detail={"text": f"key: {FAKE_KEY}"}),
        ensure_ascii=False,
    )
    _write(path, [], extra_lines=[raw])
    assert FAKE_KEY in path.read_text(encoding="utf-8")  # still at rest
    out = tail(path, 10)
    assert len(out) == 1
    assert FAKE_KEY not in out[0]
    assert "[masked]" in out[0]


def test_filter_selects_the_last_n_matching_lines(tmp_path):
    path = tmp_path / "audit.log"
    entries = (
        [_entry("device.revoke", device="phone", n=i) for i in range(3)]
        + [_entry("device.revoke", device="pad", n=10)]
        + [_entry("pair.mint", n=11)]
        + [_entry("device.revoke", device="phone", n=i) for i in range(12, 16)]
    )
    _write(path, entries)
    out = tail(path, 2, action="device.revoke", device="phone")
    assert len(out) == 2
    assert [json.loads(line)["detail"]["k"] for line in out] == [14, 15]


def test_filter_is_exact_on_action(tmp_path):
    path = tmp_path / "audit.log"
    _write(path, [_entry("pair.mint", n=1), _entry("pair", n=2)])
    out = tail(path, 10, action="pair")
    assert len(out) == 1
    assert json.loads(out[0])["detail"]["k"] == 2


def test_unparsable_lines_show_unfiltered_and_drop_when_filtering(tmp_path):
    path = tmp_path / "audit.log"
    _write(
        path,
        [_entry("device.revoke", device="phone", n=1)],
        extra_lines=["{not json"],
    )
    assert len(tail(path, 10)) == 2
    assert tail(path, 10, action="device.revoke") == [
        json.dumps(_entry("device.revoke", device="phone", n=1), ensure_ascii=False)
    ]


def test_parse_entry_and_entry_matches_shapes():
    assert parse_entry("{not json") is None
    assert parse_entry('{"no_action": 1}') is None
    entry = _entry("device.revoke", device="phone")
    assert entry_matches(entry, "device.revoke", "phone")
    assert not entry_matches(entry, "pair", None)
    assert not entry_matches(entry, None, "pad")
    assert entry_matches(entry, None, None)
    no_device = _entry("pair.mint")
    assert not entry_matches(no_device, None, "phone")  # absent never matches


# ── PN-02 S4: lines the previous version wrote still read ────────────────────

# The exact bytes the pre-PN-02 writer produced (base @ 5e4afa0): the
# reader must parse and show them verbatim — masking is identity on a
# clean line.
PREVIOUS_LINES = (
    '{"ts":"2023-11-14T22:13:20+00:00","action":"pane.reply","pane_id":"w1:p2",'
    '"session_id":"sess-9","device":"phone","identity":"req-7",'
    '"detail":{"outcome":"ok","text":"hello plain world","chars":17}}',
    '{"ts":"2023-11-14T22:13:21+00:00","action":"hook.permission.answer",'
    '"detail":{"decision":"allow","by":"voice","text":"⟨redacted⟩"}}',
    '{"ts":"2023-11-14T22:13:22+00:00","action":"pair.mint",'
    '"detail":{"via":"cli","label":"phone"}}',
)


def test_reads_previous_version_lines_verbatim(tmp_path):
    path = tmp_path / "audit.log"
    path.write_text("\n".join(PREVIOUS_LINES) + "\n", encoding="utf-8")
    out = tail(path, 10)
    assert out == list(PREVIOUS_LINES)
    for line in out:
        entry = parse_entry(line)
        assert entry is not None
