"""PN-34: the tts-plugin notification deep link joins the device exemption.

The plugin's «Abrir Web» action builds ``${WEB_URL%/}/pane/<pane_id>``
and a notification tap is a top-level navigation: the browser sends no
device bearer (the PWA keeps its token in localStorage and the service
worker passes ``/pane/`` straight to the network). The route is a pure
redirect to the shell — the same 302 whether or not the pane exists —
so exactly that one shape joins the exemption (the shape rule lives in
``access.py`` and its rows in ``test_access_gate.py``'s device
exemption matrix), and everything else under ``/pane/`` stays gated:
the mirror read, the fixed single-segment reads the router captures
first, and every non-GET method.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import herdr_brain.server as server_module
from herdr_brain import pairing
from herdr_brain.config import Settings

from tests.conftest import SETTINGS_KWARGS
from tests.test_pairing_api import LOOPBACK, FakeTools

NOT_PAIRED = "dispositivo no emparejado"
PANE_ID = "w11:p3D"


@pytest.fixture
def state_dir(tmp_path) -> Path:
    return tmp_path / "state"


def make_client(state_dir, monkeypatch, tools=FakeTools) -> TestClient:
    """The real gate over a tmp state dir, exactly like
    test_read_token_gate.make_client: loopback base URL, fail-closed
    hosts, no device paired until pair_device arms the registry."""
    monkeypatch.setattr(server_module, "BrainTools", tools)
    kwargs = {
        **SETTINGS_KWARGS,
        "audio_dir": str(state_dir / "audio"),
        "state_dir": str(state_dir),
        "allow_any_host": False,
    }
    app = server_module.create_app(settings=Settings(**kwargs))
    return TestClient(app, base_url=LOOPBACK)


class ToolsWithRealPane(FakeTools):
    """FakeTools plus exactly one REAL pane: the app's own gated read
    (GET /pane/{id}/mirror → tools.pane_mirror) answers for PANE_ID and
    refuses every other id, so the S3 comparison rides a pane whose
    existence the app itself confirms — not just a plausible-looking
    id."""

    def pane_mirror(self, pane_id, lines=None):
        if pane_id == PANE_ID:
            return {"pane_id": pane_id, "runs": [], "text": "real pane"}
        return None


def pair_device(client, state_dir) -> str:
    """Enrol out-of-band (the operator's CLI shape) and return the token."""
    store = pairing.PairingStore(state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], "phone")
    assert status == "ok", outcome
    return outcome["token"]


# ── S1/S3: the deep link itself, credential absent ───────────────────────────


def test_the_deep_link_answers_its_302_without_a_device_bearer(
    state_dir, monkeypatch
):
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    resp = client.get(f"/pane/{PANE_ID}", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"
    assert resp.content == b""


def test_the_redirect_reveals_nothing_about_the_pane(state_dir, monkeypatch):
    """S3: the handler never consults the pane, so an existing-looking
    id and a ghost id answer the same status, the same empty body and
    the same Location shape — nothing beyond the id the caller already
    built into the link. (Real existence — the app's own gated read
    confirming one id and refusing another — is pinned by
    test_the_redirect_is_identical_for_a_real_pane_and_a_ghost_one.)"""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    existing = client.get(f"/pane/{PANE_ID}", follow_redirects=False)
    ghost = client.get("/pane/ghost:000", follow_redirects=False)
    assert existing.status_code == ghost.status_code == 302
    assert existing.headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"
    assert ghost.headers["location"] == f"/?pane_id={quote('ghost:000', safe='')}"
    assert existing.content == ghost.content == b""


def test_the_redirect_is_identical_for_a_real_pane_and_a_ghost_one(
    state_dir, monkeypatch
):
    """S3 with REAL existence: the same app first proves through its
    own gated read that ``w11:p3D`` exists (mirror 200 with the bearer)
    and ``ghost:000`` does not (mirror 404); with the credential absent
    both deep links answer the same status, the same empty body and the
    same Location shape — existence changes nothing the caller can
    see."""
    client = make_client(state_dir, monkeypatch, tools=ToolsWithRealPane)
    token = pair_device(client, state_dir)

    real = client.get(
        f"/pane/{PANE_ID}/mirror", headers={"Authorization": f"Bearer {token}"}
    )
    assert real.status_code == 200
    ghost_read = client.get(
        "/pane/ghost:000/mirror", headers={"Authorization": f"Bearer {token}"}
    )
    assert ghost_read.status_code == 404

    existing = client.get(f"/pane/{PANE_ID}", follow_redirects=False)
    ghost = client.get("/pane/ghost:000", follow_redirects=False)
    assert existing.status_code == ghost.status_code == 302
    assert existing.headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"
    assert ghost.headers["location"] == f"/?pane_id={quote('ghost:000', safe='')}"
    assert existing.content == ghost.content == b""


def test_a_notification_tap_reaches_the_shell_end_to_end(state_dir, monkeypatch):
    """The tap's whole journey: 302 to the shell, and the shell —
    itself exempt — answers 200 with no bearer anywhere."""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    resp = client.get(f"/pane/{PANE_ID}")
    assert resp.history[0].status_code == 302
    assert resp.history[0].headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"
    assert resp.status_code == 200
    assert resp.request.url.params["pane_id"] == PANE_ID


def test_a_paired_client_still_gets_the_deep_link_redirect(state_dir, monkeypatch):
    """S5 preservation: a valid bearer answers the same redirect as the
    exempt unpaired navigation."""
    client = make_client(state_dir, monkeypatch)
    token = pair_device(client, state_dir)
    resp = client.get(
        f"/pane/{PANE_ID}",
        follow_redirects=False,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"


def test_a_query_string_cannot_widen_or_retarget_the_redirect(
    state_dir, monkeypatch
):
    """S2: the gate classifies on the path alone and the handler builds
    its Location from the path parameter only — a path-like query value
    is discarded, never forwarded."""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    resp = client.get(
        f"/pane/{PANE_ID}?pane_id={quote('/pane/x/mirror', safe='')}",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert resp.headers["location"] == f"/?pane_id={quote(PANE_ID, safe='')}"


# ── S2: everything nearby stays gated ────────────────────────────────────────


def test_reads_under_pane_stay_gated(state_dir, monkeypatch):
    """The sibling mirror read and the fixed single-segment reads the
    router captures before the deep link keep demanding the credential."""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)
    for path in (
        f"/pane/{PANE_ID}/mirror",
        "/pane/receipts",
        "/pane/models",
        "/pane/permission",
        "/pane/permission?pane_id=w1:p9",
    ):
        resp = client.get(path)
        assert resp.status_code == 403, path
        assert resp.json()["detail"] == NOT_PAIRED, path


def test_methods_other_than_get_stay_gated(state_dir, monkeypatch):
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        resp = client.request(method, f"/pane/{PANE_ID}")
        assert resp.status_code == 403, method
        assert resp.json()["detail"] == NOT_PAIRED, method
    # HEAD rides no exemption either; only the status is pinned here
    # (a HEAD body is not rendered).
    resp = client.head(f"/pane/{PANE_ID}")
    assert resp.status_code == 403, "HEAD"


def test_deep_link_lookalikes_stay_gated(state_dir, monkeypatch):
    """S2: a second segment, an encoded slash (the ASGI path arrives
    decoded, so ``%2F`` IS a second segment), a trailing slash, an
    empty id and an id past MAX_SESSION_ID_CHARS are not the deep-link
    shape."""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)
    for path in (
        "/pane/a/b",
        "/pane/a%2Fb",
        f"/pane/{PANE_ID}/",
        "/pane/",
        "/pane/" + "a" * 129,
    ):
        resp = client.get(path)
        assert resp.status_code == 403, path
        assert resp.json()["detail"] == NOT_PAIRED, path


def test_the_length_bound_answers_its_302_at_the_limit(state_dir, monkeypatch):
    """An id of exactly MAX_SESSION_ID_CHARS (128, server.py) is still
    the deep-link shape; one more character is past the route's own
    validation and stays gated."""
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)

    at_limit = client.get("/pane/" + "a" * 128, follow_redirects=False)
    assert at_limit.status_code == 302
    assert at_limit.headers["location"] == "/?pane_id=" + "a" * 128

    past = client.get("/pane/" + "a" * 129)
    assert past.status_code == 403
    assert past.json()["detail"] == NOT_PAIRED


@pytest.mark.parametrize(
    ("path", "status", "location"),
    [
        # Unicode, a space, '?' and '#' — all legal per the route's own
        # validation — ride the redirect with the handler's own
        # percent-encoding.
        ("/pane/%C3%A9%20%3F%23", 302, "/?pane_id=%C3%A9%20%3F%23"),
        # CR and LF are what the handler refuses; the gate refuses the
        # shape first (403) once pairing is enforced.
        ("/pane/%0D", 403, None),
        ("/pane/%0A", 403, None),
        # The encoded slash arrives decoded: a second segment.
        ("/pane/a%2Fb", 403, None),
        # A path-like query value cannot resurrect a gated fixed-name
        # read...
        ("/pane/receipts?x=/pane/a", 403, None),
        # ...nor retarget an eligible deep link.
        ("/pane/a?x=/pane/a/mirror", 302, "/?pane_id=a"),
    ],
)
def test_deep_link_independent_boundaries(
    state_dir, monkeypatch, path, status, location
):
    client = make_client(state_dir, monkeypatch)
    pair_device(client, state_dir)
    response = client.get(path, follow_redirects=False)
    assert response.status_code == status, path
    assert response.headers.get("location") == location, path
    if status == 403:
        assert response.json() == {"detail": NOT_PAIRED}, path
