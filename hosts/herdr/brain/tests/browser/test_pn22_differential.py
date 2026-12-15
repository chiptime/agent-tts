"""PN-22 phase 1 differential harness (S2b): base vs candidate, byte-stable.

The ``app.js`` partition (cockpit, herd sheet, call engine) is a REFACTOR:
the rendered DOM, the event wiring and the request sequence must be
identical to the base commit. This harness boots the SAME fixtures twice in
real Chromium at 390×844 — once from the base static tree (``git show`` of
every served file at ``PN22_BASE_REV``, materialised under the pytest temp
dir, never inside the worktree) and once from the candidate tree — drives
the same view sequence (boot → herd sheet → terminal tab → files tab →
Llamadas calls sheet) and asserts that every snapshot's DOM serialisation
and the whole request sequence are identical.

The ONLY declared normalisation is the extraction itself: the candidate
``index.html`` carries three extra ``<script src>`` tags (call-engine.js,
cockpit.js, herd-sheet.js) that the base does not have; those tags are
stripped from the serialisation before comparing. Nothing else is touched.

The calls sheet opens through a synthetic click on ``#calls-open`` (the
drawer-head button), exactly like ``test_sw_offline`` does: no call is
started and ``#call-btn`` is never touched.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.browser import conftest as harness_conftest

REPO_ROOT = Path(__file__).resolve().parents[5]
STATIC_REL = "hosts/herdr/brain/src/herdr_brain/static"
STATIC = REPO_ROOT / STATIC_REL
BASE_REV = os.environ.get("PN22_BASE_REV", "50c1efb")
NEW_MODULES = ("call-engine.js", "cockpit.js", "herd-sheet.js")
VIEWPORT = {"width": 390, "height": 844}

HERD = {
    "panes": [
        {
            "pane_id": "w1:p1", "agent": "opencode", "agent_status": "working",
            "title": "OC | repo uno", "cwd": "/repo/uno", "session_id": "ses_p1",
            "model": "claude-opus-5-5", "focused": True, "last_turn": None,
        },
        {
            "pane_id": "w1:p2", "agent": "claude", "agent_status": "blocked",
            "title": "repo dos", "cwd": "/repo/dos", "session_id": "ses_p2",
            "model": "claude-opus-5-5", "focused": False, "last_turn": None,
        },
        {
            "pane_id": "p9", "agent": "opencode", "agent_status": "idle",
            "title": "remoto", "cwd": "/remote", "session_id": "ses_p9",
            "model": "gpt-5", "host": "bluefin", "focused": False, "last_turn": None,
        },
    ],
    "peers": [{"name": "minibuch", "state": "unreachable"}],
}
VIEW = {
    "status": {
        "active": True, "pane_id": "w1:p1", "agent": "opencode",
        "agent_status": "working", "model": "claude-opus-5-5",
    },
    "screen": "$ pytest -q\n........",
    "transcript": None,
    "pending": {"detected": False, "kind": None, "excerpt": None},
}
CONVERSATION = {
    "pane_id": "w1:p1", "session_id": "ses_p1", "agent": "opencode",
    "turns": [
        {"role": "user", "text": "primera pregunta"},
        {"role": "assistant", "text": "primera respuesta del agente"},
        {"role": "user", "text": "segunda pregunta"},
        {"role": "assistant", "text": "segunda respuesta del agente"},
    ],
    "window": 20,
}
CALL_HISTORY = {
    "turns": [
        {"role": "user", "text": "historial uno", "ts": "2026-01-01T00:00:00Z"},
        {"role": "brain", "text": "respuesta uno", "ts": "2026-01-01T00:00:01Z"},
    ],
    "has_more": False,
}
CALLS = {
    "calls": [
        {"call_id": "c-1", "started_at": "2026-01-01T00:00:00Z", "ended_at": None,
         "status": "active", "turn_count": 4},
        {"call_id": "c-2", "started_at": "2025-12-31T10:00:00Z",
         "ended_at": "2025-12-31T10:05:00Z", "status": "ended", "turn_count": 9},
    ],
    "has_more": False,
}


@pytest.fixture(autouse=True)
def _require_base_revision():
    """The differential reads the PN-22 base tree from git history, which a
    shallow CI checkout does not carry: skip there, run on any full clone."""
    probe = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "cat-file", "-e", f"{BASE_REV}^{{commit}}"],
        capture_output=True,
    )
    if probe.returncode != 0:
        pytest.skip(f"base revision {BASE_REV} is not in this checkout (shallow clone)")


def _materialise_base(tmp: Path) -> Path:
    """Every served static file at BASE_REV, under the pytest temp dir."""
    base = tmp / "base-static"
    base.mkdir(parents=True, exist_ok=True)
    for path in sorted(STATIC.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(STATIC).as_posix()
        if rel in NEW_MODULES:
            continue  # the base does not have the extracted modules
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "show", f"{BASE_REV}:{STATIC_REL}/{rel}"],
            check=True, capture_output=True,
        ).stdout
        target.write_bytes(blob)
    return base


SESSION_ID_RE = re.compile(r"s-[a-z0-9]{8}-[a-z0-9]{8}")
CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}:\d{2}\b")


def _normalise(text: str) -> str:
    """The non-deterministic values both trees produce per fresh context:
    the local session id (``s-<8>-<8>``, minted at boot) and the header
    diagnostics line's wall-clock readout (renderDiag: «Última consulta
    HH:MM:SS»). Same shape on both sides, different random/time."""
    return CLOCK_RE.sub("HH:MM:SS", SESSION_ID_RE.sub("s-<session>", text))


def _strip_new_module_tags(html: str) -> str:
    for name in NEW_MODULES:
        html = re.sub(
            r'<script src="/' + re.escape(name) + r'(\?v=[A-Za-z0-9._\-]+)?"></script>\s*',
            "", html,
        )
    return html


def _settle(page, path: str, ms: int = 500) -> None:
    """Wait (bounded) for a fetch that names ``path``, then let paints land."""
    try:
        page.wait_for_function(
            "p => __karaokeHarness.fetchCalls.some(c => c.includes(p))", arg=path,
            timeout=3000,
        )
    except Exception:  # noqa: BLE001 — the view may legitimately not refetch
        pass
    page.wait_for_timeout(ms)


def _capture(karaoke_app, root: "str") -> dict:
    h = karaoke_app()
    h.respond("/herd", HERD)
    h.respond("/view", VIEW, query=("pane_id",))
    h.respond("/pane/permission", {"pending": None}, query=("pane_id",))
    h.respond("/conversation", CONVERSATION, query=("pane_id",))
    h.respond("/call-history", CALL_HISTORY)
    h.respond("/calls", CALLS)
    # pane ids ride the URL percent-encoded (the harness matches the raw path)
    h.respond("/conversation/w1%3Ap1/rendered", {"turns": []})
    h.respond("/pane/w1%3Ap1/mirror", {"text": "$ pytest -q\n........", "scrollback": []})
    h.respond("/workspace/tree", {"cwd": "/repo/uno", "tree": []}, query=("pane_id", "depth"))
    page = h.load().page
    page.set_viewport_size(VIEWPORT)
    _settle(page, "/conversation")
    _settle(page, "/herd")
    _settle(page, "/view")

    snaps = {}

    def snap(name):
        snaps[name] = _normalise(_strip_new_module_tags(
            page.evaluate("() => document.documentElement.outerHTML")))

    snap("boot")

    # Herd sheet (conversation picker) on a phone viewport.
    page.locator("#pane-picker").click()
    _settle(page, "/session/roots")
    snap("herd-sheet")
    page.locator("#conv-close").click()
    page.wait_for_timeout(500)

    # Cockpit tabs: terminal mirror, then workspace files, back to agent.
    page.locator("#tab-terminal").click()
    page.wait_for_timeout(700)
    snap("cockpit-terminal")
    page.locator("#tab-files").click()
    _settle(page, "/workspace/files")
    snap("cockpit-files")
    page.locator("#tab-agent").click()
    page.wait_for_timeout(500)

    # Llamadas popup: the calls view (calls.js history list).
    page.locator("#calls-open").evaluate("el => el.click()")
    _settle(page, "/calls")
    snap("calls-view")
    page.locator("#calls-close").evaluate("el => el.click()")
    page.wait_for_timeout(400)

    requests = [
        (r.method, _normalise(r.url.split(h.origin, 1)[-1])) for r in h.requests
    ]
    assert not h.page_errors, h.page_errors
    assert not h.blocked_requests, h.blocked_requests
    h.close()
    return {"snaps": snaps, "requests": requests}


def test_base_tree_is_materialisable(tmp_path_factory):
    base = _materialise_base(tmp_path_factory.mktemp("pn22"))
    assert (base / "index.html").is_file()
    assert (base / "app.js").is_file()
    assert not (base / "cockpit.js").exists()


def test_candidate_dom_and_requests_match_base(karaoke_app, tmp_path_factory, monkeypatch):
    base = _materialise_base(tmp_path_factory.mktemp("pn22"))
    original = harness_conftest.STATIC
    monkeypatch.setattr(harness_conftest, "STATIC", base)
    try:
        from_base = _capture(karaoke_app, "base")
    finally:
        monkeypatch.setattr(harness_conftest, "STATIC", original)
    from_candidate = _capture(karaoke_app, "candidate")

    assert from_base["requests"] == from_candidate["requests"]
    assert list(from_base["snaps"]) == list(from_candidate["snaps"])
    for name, html in from_base["snaps"].items():
        assert html == from_candidate["snaps"][name], f"DOM differs at {name}"
