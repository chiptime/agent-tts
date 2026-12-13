"""PN-17 S3 — the server-side retry contract the launch hold rides.

The PWA's launch hold (``static/app.js``, PN-17 S1) only prevents
duplicate tabs because the SERVER answers a repeated ``request_id``
from its receipt (doc 03 §4) and never receipts a refused or failed
launch. This file pins that cross-contract against the base through
the routes, in one place:

- a same-id retry replays the first success with ONE ``create_session``;
- a DIFFERENT id launches again even with the same body — which is
  exactly why a changed task must mint a fresh id client-side;
- a refused id opens nothing and stays retryable clean;
- the request body rides verbatim into ``create_session`` (the hold
  changed no field of the request shape);
- resume keeps its own receipt semantics (S4) unchanged.
"""

from __future__ import annotations

import pytest

from herdr_brain import server as server_module

from tests.test_session_routes import make_client, receipts_path


def post_launch(client, root, request_id=None, **overrides):
    body = {"harness": "claude", "cwd": str(root)}
    if request_id is not None:
        body["request_id"] = request_id
    body.update(overrides)
    return client.post("/session/new", json=body)


class TestLaunchRetryContract:
    def test_a_same_id_retry_replays_one_create(self, tmp_path, monkeypatch):
        root = tmp_path / "work"
        client, tools = make_client(tmp_path, monkeypatch)
        first = post_launch(client, root, request_id="rq-same")
        retry = post_launch(client, root, request_id="rq-same")
        assert first.status_code == retry.status_code == 200
        # The retry is answered from the receipt: same body, ONE launch.
        assert first.json() == retry.json()
        assert len(tools.calls) == 1

    def test_a_new_id_launches_again_even_with_the_same_body(
        self, tmp_path, monkeypatch
    ):
        root = tmp_path / "work"
        client, tools = make_client(tmp_path, monkeypatch)
        body_overrides = {"task": "corre los tests"}
        assert post_launch(
            client, root, request_id="rq-a", **body_overrides
        ).status_code == 200
        assert post_launch(
            client, root, request_id="rq-b", **body_overrides
        ).status_code == 200
        # The receipt keys on the id, not the body: two ids, two tabs.
        # The client hold must therefore reuse the id per RETRY and mint
        # a fresh one per NEW launch — never the reverse.
        assert len(tools.calls) == 2

    def test_a_refused_id_opens_nothing_and_retries_clean(
        self, tmp_path, monkeypatch
    ):
        root = tmp_path / "work"
        client, tools = make_client(tmp_path, monkeypatch)
        refused = post_launch(client, root, request_id="rq-r", harness="nope")
        assert refused.status_code == 422
        assert tools.calls == []
        assert not receipts_path(tmp_path).exists()
        # The hold cleared on the refusal, but even a same-id repeat is
        # clean: a refusal never poisons the id.
        fixed = post_launch(client, root, request_id="rq-r")
        assert fixed.status_code == 200
        assert len(tools.calls) == 1

    def test_the_body_rides_verbatim_into_create_session(
        self, tmp_path, monkeypatch
    ):
        root = (tmp_path / "work").resolve()
        client, tools = make_client(tmp_path, monkeypatch)
        resp = client.post("/session/new", json={
            "harness": "claude",
            "cwd": str(root),
            "workspace_id": None,
            "title": "Mi título",
            "task": "corre los tests",
            "request_id": "rq-shape",
        })
        assert resp.status_code == 200
        assert tools.calls == [{
            "agent_kind": "claude",
            "title": "Mi título",
            "task": "corre los tests",
            "cwd": str(root),
        }]

    def test_a_lost_answer_retry_never_second_sources_the_pane(
        self, tmp_path, monkeypatch
    ):
        # The receipt stores the first response: the replay hands back
        # the SAME pane id, so a retried tap can never point the
        # operator at a second, different tab.
        root = tmp_path / "work"
        client, _ = make_client(tmp_path, monkeypatch)
        first = post_launch(client, root, request_id="rq-pane")
        second = post_launch(client, root, request_id="rq-pane")
        assert first.json()["pane_id"] == second.json()["pane_id"]


class TestResumeRetryContract:
    @staticmethod
    def _seed(tmp_path, monkeypatch):
        root = (tmp_path / "work").resolve()
        monkeypatch.setattr(
            server_module,
            "resume_target",
            lambda h, s: {"cwd": str(root), "title": "Fix the login"},
        )
        return root

    def test_a_same_id_retry_replays_one_resume(self, tmp_path, monkeypatch):
        self._seed(tmp_path, monkeypatch)
        client, tools = make_client(tmp_path, monkeypatch)
        body = {"harness": "claude", "session_id": "abc", "request_id": "rq-r"}
        first = client.post("/session/resume", json=body)
        retry = client.post("/session/resume", json=body)
        assert first.status_code == retry.status_code == 200
        assert first.json() == retry.json()
        assert len(tools.resume_calls) == 1

    def test_a_new_id_resumes_again(self, tmp_path, monkeypatch):
        self._seed(tmp_path, monkeypatch)
        client, tools = make_client(tmp_path, monkeypatch)
        client.post("/session/resume", json={
            "harness": "claude", "session_id": "abc", "request_id": "rq-r1",
        })
        client.post("/session/resume", json={
            "harness": "claude", "session_id": "abc", "request_id": "rq-r2",
        })
        assert len(tools.resume_calls) == 2

    def test_resume_receipts_share_the_launch_store(self, tmp_path, monkeypatch):
        # One receipt file backs both routes (the resume receipt rides
        # the same store; PN-17 changed neither).
        self._seed(tmp_path, monkeypatch)
        client, _ = make_client(tmp_path, monkeypatch)
        client.post("/session/resume", json={
            "harness": "claude", "session_id": "abc", "request_id": "rq-rs",
        })
        saved = receipts_path(tmp_path).read_text()
        assert "rq-rs" in saved


@pytest.mark.parametrize(
    ("harness", "kind"),
    [("claude", "claude"), ("codex", "codex"), ("pi", "pi")],
)
def test_other_harnesses_launch_unchanged(tmp_path, monkeypatch, harness, kind):
    """S3: harnesses other than the sheet-offer change keep launching."""
    root = (tmp_path / "work").resolve()
    client, tools = make_client(tmp_path, monkeypatch)
    resp = post_launch(client, root, request_id=f"rq-{kind}", harness=harness)
    assert resp.status_code == 200
    assert tools.calls == [{
        "agent_kind": kind,
        # The route still defaults an absent title from harness + folder.
        "title": f"{kind} · {root.name}",
        "task": "",
        "cwd": str(root),
    }]
