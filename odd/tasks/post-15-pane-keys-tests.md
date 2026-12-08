# POST-15 — Reparar 4 tests browser heredados (`#view-screen`)

Objetivo: los 4 tests de `tests/browser/test_pane_keys.py` y
`tests/browser/test_pane_keys_races.py` que esperan el locator eliminado
`#view-screen` vuelven a pasar apuntando al contenedor real de la salida
`/view` (hoy `#mirror-screen`, en la pestaña «Terminal»), sin debilitar
las aserciones de los invariantes que protegen.

Branch: `fix/post-15-pane-keys-tests` (base `main` @ `0d597fd`) · Delivery:
work-unit commits locales, sin push/PR · Runner (C4): desde
`hosts/herdr/brain/`, `uv run --extra dev python -m pytest tests/browser/test_pane_keys.py tests/browser/test_pane_keys_races.py -q`

## Specs

- **S1** — Los 4 tests nombrados pasan apuntando al contenedor real donde
  `renderScreen` pinta hoy la salida `/view`: `#mirror-screen`
  (`<pre class="view-screen">`, `index.html:4027`, alias `viewScreen` en
  `app.js:135-136`), dentro de `#terminal-panel`. Los tests NO cambian de
  pestaña ni declaran rutas nuevas (evita tráfico `/pane/{id}/mirror` no
  declarado que el harness fail-closed bloquearía, C3). Los 4 tests:
  1. `test_pane_keys.py::test_a_focus_poll_cannot_answer_a_different_visible_dialog` (aserción `:143`)
  2. `test_pane_keys_races.py::test_explicit_switch_before_and_after_the_new_view` (`:64` via `load()`)
  3. `test_pane_keys_races.py::test_late_old_view_and_herd_repaint_keep_the_same_target` (`:64`/`:79`/`:82`)
  4. `test_pane_keys_races.py::test_a_new_view_cannot_change_an_already_tapped_request` (`:64` via `load()`)
- **S2** — Las aserciones de invariantes se mantienen igual de estrictas
  (mismos textos, mismos matchers `to_have_text`/`to_contain_text`, misma
  lectura de `data-pane` en `#pane-reply-keys`): el target del pad y la
  pantalla pintada SIEMPRE concuerdan; una respuesta tardía o fuera de
  orden de `/view` repinta pantalla y target juntos; el poll de foco no
  puede responder un diálogo visible distinto; una vista nueva no puede
  cambiar una petición ya tocada.
- **S3** — Los 7 tests que ya pasan siguen pasando sin cambiar su intención
  (cero ediciones en ellos).
- **S4** — Cero cambios fuera de `owns`:
  `hosts/herdr/brain/tests/browser/test_pane_keys.py`,
  `hosts/herdr/brain/tests/browser/test_pane_keys_races.py`,
  `odd/tasks/post-15-pane-keys-tests.md`. En particular NI UN BYTE en
  `hosts/herdr/brain/src/herdr_brain/static/` (C2: no re-pinnear digests;
  el mutante de la prueba de mordida es temporal y se revierte, nunca se
  commitea).

## Tasks

- T1 (S1,S2,S3,S4) — Adaptar selectores `#view-screen` → `#mirror-screen`
  en ambos ficheros de test (route: inline) — commit: `5ac190a`
- T2 (S2) — Prueba de mordida: mutante temporal en `static/app.js`
  (invertir prioridad `viewed`), suite en rojo con los tests de
  invariantes, revertir con `git checkout --` (route: inline) — commit: n/a
  (no se commitea el mutante; evidencia en L5)

## Log

- L1 (petición original del lead, verbatim): «Reparar 4 tests browser
  preexistentes en test_pane_keys.py y test_pane_keys_races.py (esperan
  locator #view-screen eliminado en el rediseño de 2 pestañas)». Dossier:
  `/home/bruno/.local/state/herdr-fleet/parity-post/dossiers/panekeys.md`.
- L2 — RED observado (worktree propio, 2026-12-08, sobre `0d597fd`):
  `uv run --extra dev python -m pytest tests/browser/test_pane_keys.py
  tests/browser/test_pane_keys_races.py -q` → `4 failed, 7 passed in
  34.34s`. Error común: `Expect "to_contain_text"/"to_have_text"
  locator("#view-screen") ... element(s) not found`.
- L3 — Diagnóstico (confirma la hipótesis del lead): `renderView`
  (`app.js:6166-6174`) llama `renderScreen` (`app.js:4752-4768`) que
  escribe `view.screen` en `viewScreen === $("mirror-screen")`
  (`app.js:135-136`), dentro de `#terminal-panel` (oculto por defecto; la
  pestaña activa inicial es «Vista del agente», `index.html:3993`). El
  paint ocurre INCONDICIONALMENTE ante cada respuesta `/view`, haya o no
  pestaña visible: los textos quedan en `#mirror-screen` sin tocar pestañas.
  `renderPending` fija `#pane-reply-keys[data-pane]` desde `viewed =
  view.status.pane_id || lastEffectivePane || selectedPane`
  (`app.js:2829`); `sendKey` lee ese atributo al tocar (`app.js:3602`).
  Mutante de mordida elegido: invertir la prioridad a
  `(lastEffectivePane || selectedPane) || viewedPane` — el pad seguiría el
  foco del herd en vez de la vista pintada (la regresión original).
- L4 — GREEN (T1): misma suite → `11 passed in 12.59s`; corrida dos veces
  más seguidas (flakiness) → `11 passed in 12.66s` y `11 passed in
  13.26s`. Commit del fix: `5ac190a` (unidad `test(brain):` con ambos
  ficheros de test); este doc: `fd1c521`.
- L5 — Prueba de mordida (T2): mutante temporal
  `var viewed = lastEffectivePane || selectedPane || viewedPane;` en
  `app.js:2829` (sed, sin commitear) → suite → `4 failed, 7 passed in
  13.63s`: los MISMOS 4 tests adaptados fallan, con la evidencia exacta
  del invariante roto (`{'pane_id': 'w1:p9'} != {'pane_id': 'w1:p2'}` —
  el pad respondió al pane enfocado por el herd en vez del pintado).
  Revertido con `git checkout -- hosts/herdr/brain/src/herdr_brain/
  static/app.js`; `git status` limpio salvo los ficheros de owns.
  Los tests leen el elemento REAL pintado, no pasan en vacío.
- L6 — Acceptance restante: `uv run --extra dev python -m pytest
  tests/browser/test_karaoke_harness.py -q` (proceso separado) →
  `12 passed in 11.70s` — cero cambios en `static/` ni en
  `EXPECTED_DIGESTS` (S4/C2 cumplidos).
- L7 — Gaps/riesgos: ninguno conocido. Nota: las aserciones sobre
  `#mirror-screen` funcionan con el panel de la pestaña Terminal oculto
  (`textContent` de un `<pre>` oculto); los tests NO ejercitan la
  visibilidad de la pestaña, solo el paint y el target, que es el
  invariante que protegen. Si un hito futuro quiere cubrir la visibilidad
  de la pestaña Terminal, necesitará declarar `/pane/{id}/mirror` en el
  harness (tráfico fail-closed, C3).

## Verificador independiente (panekeys-v)

Veredicto del verificador independiente `panekeys-v` (read-only sobre
`fd1c521`), transmitido por el lead 2026-12-08. Evidencia observada,
literal:

> Veredicto PASS global.
> S1 PASS - pytest tests/browser/test_pane_keys.py test_pane_keys_races.py -q -> 11 passed in 12.98s; 4 named tests individually -> 4 passed in 8.45s; paint target confirmed in code: app.js:135-136 viewScreen=$("mirror-screen"), renderScreen app.js:4752-4768 paints it (called at :6172), index.html:4027 <pre id=mirror-screen class=view-screen>; no #tab-terminal clicks; no /pane/{id}/mirror routes (C3)
> S2 PASS - locator-only swap #view-screen->#mirror-screen at 4 assertion sites; same texts/matchers; data-pane read on #pane-reply-keys intact; no skip/xfail/force/waits; no assertion weakened
> S3 PASS - 11 collected (8+3); the 7 base-passing items have zero edits
> S4 PASS - exactly 3 files +108/-6; git diff vs static/ and ROADMAP.md empty; worktree clean @ fd1c521
> BITE: replicated (scratch detached worktree @ fd1c521; mutant app.js:2829 inverted viewed priority -> 4 failed, 7 passed in 12.14s, same 4 tests; AssertionError pad target w1:p2 != painted w1:p9). Scratch removed; your worktree untouched.
> GAPS (advisory, non-blocking): doc L4 cites a197552 as the doc commit; on the branch it is fd1c521.

El gap advisory (SHA obsoleto en L4) se corrige en este mismo commit.
