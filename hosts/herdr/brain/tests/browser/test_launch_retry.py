"""Browser proof for the launch retry hold (PN-17 S1) at 390×844.

One isolated harness (route-only KaraokeHarness, synthetic data,
websockets blocked, no real brain service), separate from the unit/API
suites, mirroring tests/browser/test_resume_sheet_safety.py.

POST /session/new is doubled at the browser with the receipt semantics
the PWA rides (S2, doc 03 §4): a request id the mock has never seen
launches exactly ONCE (counted) before its outcome script runs; a
repeat of that same id replays the stored success WITHOUT a second
launch — one tab. A "lost" outcome aborts the connection AFTER
registering — the launch already happened, the answer never reaches
the page — which is exactly the case a retried launch answers with the
SAME request id (PN-17 S1). A parsed refusal (422, never receipted)
clears the hold: the next tap of the same form mints a fresh id.

Runs from hosts/herdr/brain, in its own process:
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python \
        -m pytest -p no:cacheprovider tests/browser/test_launch_retry.py
"""

import json

import pytest
from playwright.sync_api import Route

ROOTS = {
    "roots": [{"path": "/srv/work", "label": "Work"}],
    "recents": [],
    "harnesses": ["claude", "opencode", "codex", "pi"],
    "spaces": [],
}
RECENT = {"harnesses": [], "sessions": []}
LAUNCH_FAILED_ES = "No se pudo lanzar la sesión — prueba otra vez"
LAUNCHED_ES = "Sesión lanzada"
ERR_HARNESS_ES = "Ese agente no está en la lista del servidor"


class LaunchBoundary:
    """POST /session/new doubled at the browser.

    Registered AFTER the harness's wildcard route, so Playwright's
    newest-first matching hands every /session/new request here while
    the fail-closed wildcard still owns everything else. Refusals are
    never receipted, mirroring the server: the id store registers only
    after every refusal passed and only on success.
    """

    def __init__(self, harness, first_outcome: str = "ok", refuse_all: bool = False):
        self.page = harness.page
        self.requests: list = []
        self.launches = 0
        self.refusals = 0
        self.receipts: dict = {}
        self.first_outcome = first_outcome
        self.refuse_all = refuse_all
        harness.page.context.route("**/session/new", self._handle)

    def _handle(self, route: Route) -> None:
        body = json.loads(route.request.post_data or "{}")
        request_id = body.get("request_id")
        self.requests.append({
            "request_id": request_id,
            "harness": body.get("harness"),
            "cwd": body.get("cwd"),
            "workspace_id": body.get("workspace_id"),
            "title": body.get("title"),
            "task": body.get("task"),
        })
        if request_id in self.receipts:
            # Replay: the SAME id answered from its receipt, NO second launch.
            route.fulfill(status=200, json=self.receipts[request_id])
            return
        if self.refuse_all:
            self.refusals += 1
            route.fulfill(status=422, json={"detail": "unknown_harness"})
            return
        outcome = self.first_outcome
        self.first_outcome = "ok"  # the script covers the FIRST launch only
        if outcome == "refused":
            self.refusals += 1
            route.fulfill(status=422, json={"detail": "unknown_harness"})
            return
        self.launches += 1
        self.receipts[request_id] = {
            "ok": True,
            "result": (
                f"Panel creado: tab=w1:t7 pane=w1:p7 agente=op ({body.get('harness')}) "
                f"en {body.get('cwd')}."
            ),
            "pane_id": "w1:p7",
        }
        if outcome == "lost":
            route.abort("connectionreset")  # answer lost AFTER registering
            return
        route.fulfill(status=200, json=self.receipts[request_id])


def open_new_sheet(page) -> None:
    """Real UI path: the header picker -> conversation sheet -> new."""
    page.click("#pane-picker")
    page.wait_for_function(
        "() => document.getElementById('conv-sheet').classList.contains('open')"
    )
    page.click("#conv-new")
    page.wait_for_function(
        "() => document.getElementById('new-sheet').classList.contains('open')"
    )


def arm_launch_form(page, task: str = "corre los tests") -> None:
    """Pick harness + folder and type the task through the real controls."""
    page.select_option("#new-harness", "claude")
    page.click("#new-folders button.ns-folder[data-path='/srv/work']")
    page.fill("#new-task", task)
    page.wait_for_function(
        "() => !document.getElementById('new-launch').disabled"
    )


def wait_for_toast(page, text: str) -> None:
    page.wait_for_function(
        """text => {
            const el = document.getElementById('toast');
            return el && (el.textContent || '').includes(text);
        }""",
        arg=text,
    )


@pytest.fixture
def phone_app(karaoke_app):
    """A booted harness at the phone's 390×844 viewport."""
    harness = karaoke_app()
    harness.respond("/session/roots", ROOTS)
    harness.respond("/sessions/recent", RECENT, query=("harness",))
    harness.load()
    harness.page.set_viewport_size({"width": 390, "height": 844})
    return harness


def test_lost_launch_answer_retries_on_one_id_and_a_changed_task_mints_fresh(
    phone_app,
):
    """S1: a tap whose answer was lost retries with the SAME request id —
    the receipt answers instead of a second tab; changing the task starts
    a NEW launch with a fresh id."""
    harness = phone_app
    mock = LaunchBoundary(harness, first_outcome="lost")
    page = harness.page

    open_new_sheet(page)
    arm_launch_form(page)
    page.click("#new-launch")
    # The launch registered but the answer was lost on the network.
    wait_for_toast(page, LAUNCH_FAILED_ES)
    assert mock.launches == 1
    assert len(mock.requests) == 1

    page.click("#new-launch")  # the SAME launch retried after the loss
    wait_for_toast(page, LAUNCHED_ES)
    page.wait_for_function(
        "() => !document.getElementById('new-sheet').classList.contains('open')"
    )
    assert mock.launches == 1, (
        "the retry must ride the receipt, never open a second tab"
    )
    assert len(mock.requests) == 2
    assert mock.requests[0]["request_id"] == mock.requests[1]["request_id"]

    # A CHANGED task is a new launch: fresh id, its own launch.
    open_new_sheet(page)
    arm_launch_form(page, task="otra tarea distinta")
    page.click("#new-launch")
    wait_for_toast(page, LAUNCHED_ES)
    assert mock.launches == 2
    assert len(mock.requests) == 3
    assert mock.requests[2]["request_id"] != mock.requests[0]["request_id"]
    assert mock.requests[2]["task"] == "otra tarea distinta"
    # Every request kept the unchanged launch shape (server contract).
    for entry in mock.requests:
        assert entry["harness"] == "claude"
        assert entry["cwd"] == "/srv/work"
        assert entry["workspace_id"] is None


def test_parsed_refusal_clears_the_launch_hold(phone_app):
    """S1: a confirmed refusal is a known outcome — the hold clears and
    the next tap of the SAME form mints a FRESH id (the server never
    receipted the refused launch, so a repeat is a new attempt)."""
    harness = phone_app
    mock = LaunchBoundary(harness, refuse_all=True)
    page = harness.page

    open_new_sheet(page)
    arm_launch_form(page)
    page.click("#new-launch")
    wait_for_toast(page, ERR_HARNESS_ES)
    assert mock.refusals == 1
    assert len(mock.requests) == 1

    page.click("#new-launch")  # same form, but the hold already cleared
    wait_for_toast(page, ERR_HARNESS_ES)
    assert len(mock.requests) == 2
    assert mock.refusals == 2
    assert mock.requests[1]["request_id"] != mock.requests[0]["request_id"]
    assert mock.launches == 0, "a refused id never opens a tab"
