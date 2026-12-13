/* PN-05 S7: no raw user-facing literals in the files this milestone
 * touches and the audit's listed spots.
 *
 * The audit flagged error toasts, static labels of index.html, the
 * reader's role labels and the files placeholder; the sweep on the
 * current base added the files diff/search painter strings, the
 * test-stream probe toast/prompt and the remaining role-label
 * fallbacks. Every converted string now rides the dictionary in es and
 * en (the es values are byte-identical to what the UI showed before —
 * the boot must not change); this test pins BOTH the keys and the
 * absence of the raw literals in the sources.
 *
 * Deliberately left raw (documented in odd/tasks/pn-05-composer-
 * feedback.md L7): role IDENTIFIERS ("user"/"brain"/"assistant" —
 * data, never painted), vendored mermaid.min.js and the out-of-scope
 * mermaid-viewer.js strings, settings.js tr() fallbacks (already t()-bound),
 * the developer diagnostics panel's technical labels, and the bare
 * "diff" chip fallback (identical in both locales). */

const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "src", "herdr_brain", "static");
const es = require(path.join(STATIC, "i18n", "es.js"));
const en = require(path.join(STATIC, "i18n", "en.js"));
const appJs = fs.readFileSync(path.join(STATIC, "app.js"), "utf8");
const indexHtml = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");

const NEW_KEYS = [
  "reader.you", "reader.brain", "reader.agent", "reader.empty_answer",
  "msg.state_fallback",
  "files.no_matches", "files.match_one", "files.match_many",
  "files.limit_reached", "files.diff_clean", "files.commit_ref",
  "files.changes_chip", "files.clean_chip", "files.clean_showing_commit",
  "files.search_placeholder", "files.search_content_placeholder",
  "files.search_clear_title",
  "files.search_modes_aria", "files.mode_filename", "files.mode_filename_title",
  "files.mode_content", "files.mode_content_title", "files.results_aria",
  "files.commits_aria",
  "terminal.wrap_title", "terminal.end_title",
  "tabs.model_tag_title", "history.find_close",
  "call.test_stream", "call.test_stream_title", "call.test_stream_aria",
  "call.test_stream_toast", "call.test_stream_prompt",
];

test("every converted string rides the dictionary in es and en", () => {
  for (const key of NEW_KEYS) {
    assert.equal(typeof es[key], "string", "es missing " + key);
    assert.ok(es[key].length > 0, "es empty " + key);
    assert.equal(typeof en[key], "string", "en missing " + key);
    assert.ok(en[key].length > 0, "en empty " + key);
  }
});

test("the raw literals are gone from app.js", () => {
  const rawInApp = [
    'who.textContent = role === "user" ? "tú" : "brain"',
    'who.textContent = "brain"',
    'turn.role === "user" ? "tú" : "agente"',
    'role === "user" ? "tú" : "agente"',
    "No se pudo enviar el mensaje: ",
    "Sin coincidencias para «",
    ' + " coincidencia" + ',
    '"Cambios sin confirmar"',
    '"Workspace limpio (sin cambios pendientes)"',
    '"⎇ " + (hasWorkingChanges ? "Cambios ("',
    '"Árbol limpio: mostrando último commit "',
    "⚡ Disparando pregunta de prueba para streaming",
    "Explícame brevemente en tres frases cortas",
    "(respuesta vacía)",
    'message.state || "enviado"',
  ];
  for (const raw of rawInApp) {
    assert.ok(!appJs.includes(raw), "app.js still carries the raw literal: " + raw);
  }
});

test("app.js paints the search placeholder through the dictionary", () => {
  assert.ok(!appJs.includes('? "Buscar por nombre (ej: app.js)..."'),
    "the filename-mode placeholder is still a raw literal");
  assert.ok(!appJs.includes('? "Buscar texto en archivos (ej: list_tree)..."'),
    "the content-mode placeholder is still a raw literal");
});

test("the converted index.html elements carry their i18n attributes", () => {
  const idAttrs = {
    "tab-model-tag": "data-i18n-title=\"tabs.model_tag_title\"",
    "history-find-close": "data-i18n-aria-label=\"history.find_close\"",
    "terminal-wrap-toggle": "data-i18n-title=\"terminal.wrap_title\"",
    "terminal-scroll-bottom": "data-i18n-title=\"terminal.end_title\"",
    "files-search-input": "data-i18n-placeholder=\"files.search_placeholder\"",
    "files-search-clear": "data-i18n-title=\"files.search_clear_title\"",
    "files-mode-filename": "data-i18n=\"files.mode_filename\"",
    "files-mode-content": "data-i18n=\"files.mode_content\"",
    "files-search-results": "data-i18n-aria-label=\"files.results_aria\"",
    "files-commit-bar": "data-i18n-aria-label=\"files.commits_aria\"",
    "call-test-stream": "data-i18n=\"call.test_stream\"",
  };
  for (const [id, attr] of Object.entries(idAttrs)) {
    const markup = indexHtml.split('id="' + id + '"')[1] || "";
    assert.ok(markup.includes(attr), "#" + id + " is missing " + attr);
  }
  // The search mode radiogroup rides the aria key too.
  assert.ok(indexHtml.includes("data-i18n-aria-label=\"files.search_modes_aria\""),
    "the search-mode radiogroup is missing its aria key");
});
