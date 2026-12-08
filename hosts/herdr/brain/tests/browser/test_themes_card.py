"""The Ajustes themes card (POST-04B): selector / importer / exporter.

The card is what's under test: OPENING Ajustes fires GET /themes
exactly once through readFetch (the device bearer rides withDeviceAuth)
and NOTHING fires at boot (C3 — the conftest fails closed on undeclared
traffic). Selecting a theme applies sanitized CSS custom properties on
:root, persists the clean schema:1 doc in localStorage, and a RELOAD
restores it from storage alone without a single /themes request. The
422 import reason lands verbatim as text (C1); presets carry no Borrar
control; deleting a user theme rides DELETE on the write transport.

Per the repo's own rule, color application is verified against the
LIVE document (computed style), not just the DOM strings.
"""

from __future__ import annotations

import json

from playwright.sync_api import expect

from herdr_brain.themes import BUILT_INS

USER_THEME = {
    "schema": 1,
    "id": "verde-noche",
    "name": "Verde noche",
    "description": "Un verde propio",
    "tokens": {
        "bg": "#0f1a12", "panel": "#12211a", "text": "#e6efe9",
        "muted": "#9fb3a6", "line": "#24352b",
        "accent": "#8fe3b0", "danger": "#ff8f8f", "warn": "#ffd27f",
        "blue": "#9cc4ff", "chip-bg": "#1a2b21",
        "cockpit-bg": "#0a120d", "terminal-bg": "#0a0a0a",
        "warn-wash": "#3b2f11",
        "user-wash": "rgba(143,227,176,0.14)",
        "user-line": "rgba(143,227,176,0.40)",
        "oc-bg": "#0a0a0a", "oc-panel": "#141414",
        "oc-purple": "#9d7cd8", "oc-green": "#7fd88f",
        "oc-amber": "#f5a742", "oc-blue": "#5c9cf5",
    },
    "built_in": False,
}


def _catalog(entries):
    return {"themes": entries, "skipped": []}


def _builtins():
    return [{**d, "built_in": True} for d in BUILT_INS]


# The harness context runs with accept_downloads=False, so the blob
# download is verified through shims: URL.createObjectURL records the
# blob synchronously (its text fills in async) and the anchor click
# stamps the download name onto the last entry.
EXPORT_SHIM = """
(() => {
    window.__exported = [];
    const origCreate = URL.createObjectURL.bind(URL);
    URL.createObjectURL = (blob) => {
        const url = origCreate(blob);
        const entry = { url, name: null, text: null };
        window.__exported.push(entry);
        blob.text().then((text) => { entry.text = text; });
        return url;
    };
    const origClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
        if (this.download && window.__exported.length) {
            window.__exported[window.__exported.length - 1].name = this.download;
        }
        return origClick.call(this);
    };
})();
"""


def _themes_page(karaoke_app, *, entries=None, init_script=None):
    harness = karaoke_app()
    harness.respond("/themes", _catalog(entries if entries is not None
                                        else _builtins()))
    if init_script:
        harness.page.add_init_script(init_script)
    page = harness.load().page
    return harness, page


def _requests(harness, path, method=None):
    out = []
    for r in harness.requests:
        if not r.url.endswith(path):
            continue
        if method is not None and r.method != method:
            continue
        out.append(r)
    return out


def _root_var(page, name):
    return page.evaluate(
        "(name) => getComputedStyle(document.documentElement)"
        ".getPropertyValue(name).trim()",
        name,
    )


def test_boot_is_silent_and_opening_ajustes_fetches_the_catalog_once(karaoke_app):
    harness, page = _themes_page(karaoke_app)
    assert _requests(harness, "/themes") == []

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    expect(page.locator("#themes-box .themes-item")).to_have_count(4)

    assert len(_requests(harness, "/themes")) == 1
    # presets carry no Borrar control (S5)
    assert page.locator("#themes-box .themes-delete").count() == 0
    # exactly one active row, the resolved base palette
    assert page.locator("#themes-box .themes-item.active").count() == 1


def test_catalog_lists_the_four_presets_in_order(karaoke_app):
    _harness, page = _themes_page(karaoke_app)
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    expect(page.locator("#themes-box .themes-item")).to_have_count(4)
    names = [t.strip() for t in
             page.locator("#themes-box .themes-item").all_text_contents()]
    assert names == ["Claro", "Oscuro", "Alto contraste (sol)", "Alto contraste (noche)"]


def test_selecting_a_user_theme_applies_live_tokens_and_persists(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME])
    before_bg = _root_var(page, "--bg")

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    expect(page.locator("#themes-box .themes-item")).to_have_count(5)

    page.locator("#themes-box .themes-item", has_text="Verde noche").click()

    # the LIVE document paints the theme (computed style, not strings)
    assert _root_var(page, "--bg") == USER_THEME["tokens"]["bg"]
    assert _root_var(page, "--accent") == USER_THEME["tokens"]["accent"]
    body_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
    assert body_bg != "rgba(0, 0, 0, 0)"
    stored = json.loads(page.evaluate("() => localStorage.getItem('herdr-brain-theme-doc')"))
    assert stored["id"] == "verde-noche"
    assert "built_in" not in stored
    assert before_bg != _root_var(page, "--bg")


def test_reload_restores_the_theme_from_storage_without_a_fetch(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME])
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    page.locator("#themes-box .themes-item", has_text="Verde noche").click()
    assert _root_var(page, "--bg") == USER_THEME["tokens"]["bg"]

    fetched_before = len(_requests(harness, "/themes"))
    page.reload()
    # after a reload the drawer may stay hidden in this harness — the
    # boot marker is the app shell being attached, not that view
    expect(page.locator("#conversation")).to_be_attached()

    # C3: the boot applied the stored doc — zero catalog traffic
    assert len(_requests(harness, "/themes")) == fetched_before
    assert _root_var(page, "--bg") == USER_THEME["tokens"]["bg"]
    assert _root_var(page, "--accent") == USER_THEME["tokens"]["accent"]


def test_claro_selection_drives_the_existing_toggle_and_clears_overrides(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME])
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    page.locator("#themes-box .themes-item", has_text="Verde noche").click()
    assert _root_var(page, "--bg") == USER_THEME["tokens"]["bg"]

    page.locator("#themes-box .themes-item", has_text="Claro").click()
    # overrides are gone: the stylesheet's light value rides again
    assert _root_var(page, "--bg") == "#f4f6f9"
    assert page.evaluate(
        "() => localStorage.getItem('herdr-brain-theme-doc')"
    ) is None
    # the toggle button now reads the explicit light mode
    expect(page.locator("#theme-btn")).to_have_text("Tema: Claro")


def test_import_422_shows_the_exact_reason_and_applies_nothing(karaoke_app):
    harness, page = _themes_page(karaoke_app)
    detail = "contraste insuficiente: text/bg 4.48:1 < 4.5:1"
    harness.respond("/themes/import", {"detail": detail}, method="POST", status=422)

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    page.locator("#themes-box .themes-import-toggle").click()
    page.locator("#themes-box textarea").fill(json.dumps(USER_THEME))
    page.locator("#themes-box .themes-import-run").click()

    expect(page.locator("#themes-box .themes-error")).to_contain_text(detail)
    assert len(_requests(harness, "/themes/import", method="POST")) == 1
    assert page.evaluate(
        "() => localStorage.getItem('herdr-brain-theme-doc')"
    ) is None


def test_import_ok_applies_the_theme_and_refetches_the_catalog(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME])
    harness.respond("/themes/import", {**USER_THEME, "built_in": False},
                    method="POST", status=200)

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    page.locator("#themes-box .themes-import-toggle").click()
    page.locator("#themes-box textarea").fill(json.dumps(USER_THEME))
    page.locator("#themes-box .themes-import-run").click()

    expect(page.locator("#themes-box .themes-ok")).to_contain_text("importado")
    assert _root_var(page, "--accent") == USER_THEME["tokens"]["accent"]
    stored = json.loads(page.evaluate("() => localStorage.getItem('herdr-brain-theme-doc')"))
    assert stored["id"] == "verde-noche"
    assert len(_requests(harness, "/themes/import", method="POST")) == 1


def test_delete_user_theme_rides_two_taps_and_a_delete_request(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME])
    harness.respond("/themes/verde-noche", {"ok": True}, method="DELETE")

    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    expect(page.locator("#themes-box .themes-delete")).to_have_count(1)

    # first tap only arms (nothing on the wire)
    page.locator("#themes-box .themes-delete").click()
    expect(page.locator("#themes-box .themes-delete")).to_have_text("¿Borrar?")
    assert len(_requests(harness, "/themes/verde-noche", method="DELETE")) == 0

    # second tap fires; the refetched catalog no longer lists the theme
    harness.respond("/themes", _catalog(_builtins()))
    page.locator("#themes-box .themes-delete").click()
    expect(page.locator("#themes-box .themes-item")).to_have_count(4)
    assert len(_requests(harness, "/themes/verde-noche", method="DELETE")) == 1


def test_export_downloads_the_active_theme_as_json(karaoke_app):
    harness, page = _themes_page(karaoke_app, entries=_builtins() + [USER_THEME],
                                 init_script=EXPORT_SHIM)
    page.locator("#settings-btn").click()
    expect(page.locator("#settings-sheet")).to_be_visible()
    page.locator("#themes-box .themes-item", has_text="Verde noche").click()

    page.locator("#themes-box .themes-export").click()
    expect(page.locator("#themes-box .themes-ok")).to_be_visible()
    page.wait_for_function(
        "() => (window.__exported || []).length === 1 && !!window.__exported[0].text"
    )
    exported = page.evaluate("() => window.__exported")
    assert exported[0]["name"] == "verde-noche.json"
    body = json.loads(exported[0]["text"])
    assert body["schema"] == 1
    assert body["id"] == "verde-noche"
    assert body["tokens"] == USER_THEME["tokens"]
