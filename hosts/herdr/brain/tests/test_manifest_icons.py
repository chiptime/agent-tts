"""PN-05 S6 correction 1: every manifest icon answers unpaired.

The PWA shell loads before any credential exists (the guard exempts
static assets BY SHAPE at the root), and the browser fetches manifest
icons WITHOUT any credential — paired or not, that is how installable
icons work. The first cut served the PNGs from ``static/icons/``, a
shape the root-shape exemption does not cover, so the live service
403'd every icon fetch. Nothing on the branch could see it: the
browser harness never passes through the real guard.

This pins the WHOLE declared set against the REAL middleware with
pairing enforced, plus the manifest itself, plus the fail-closed
control that proves the gate is actually on (a non-exempt read must
stay 403 unpaired). The icons now live at the static root, exactly the
shape the access design comment chose (root name + asset suffix, no
exact list that would silently gate the next file someone drops in).
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from herdr_brain.pairing import PairingStore
from herdr_brain.server import STATIC_DIR, create_app


def _enforced_client(settings):
    """The real app with pairing ENFORCED: one device enrolled in the
    same state dir the app's own PairingStore reads per request."""
    store = PairingStore(settings.state_dir)
    minted = store.mint()
    status, outcome = store.claim(minted["code"], "regression-phone")
    assert status == "ok", outcome
    return TestClient(create_app(settings=settings))


def test_every_declared_icon_and_the_manifest_answer_unpaired(settings):
    client = _enforced_client(settings)

    manifest = json.loads(
        (STATIC_DIR / "manifest.webmanifest").read_text(encoding="utf-8")
    )
    srcs = [icon["src"] for icon in manifest["icons"]]
    assert len(srcs) >= 4, srcs
    pngs = [src for src in srcs if src.endswith(".png")]
    assert len(pngs) >= 4, srcs

    # The manifest itself rides the root-shape exemption (webmanifest).
    assert client.get("/manifest.webmanifest").status_code == 200

    for src in srcs:
        # NO device bearer anywhere: exactly what the browser does when
        # it fetches installable icons.
        response = client.get(src)
        assert response.status_code == 200, (src, response.status_code)
        if src.endswith(".png"):
            assert response.headers["content-type"] == "image/png", src
            assert response.content[:8] == b"\x89PNG\r\n\x1a\n", src


def test_unpaired_nonexempt_reads_stay_refused(settings):
    """The fail-closed control: with the gate ON, a non-exempt read
    without a credential is still refused — the exemption above is not
    the whole gate silently off."""
    client = _enforced_client(settings)
    assert client.get("/herd").status_code == 403
    # And the refusal is the pairing signal the PWA acts on.
    assert client.get("/herd").json() == {"detail": "dispositivo no emparejado"}
