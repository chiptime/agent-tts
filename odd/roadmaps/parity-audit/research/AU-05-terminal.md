# AU-05 — Terminal, historial, respuestas y launchers (fichas 05 y 06)

Worker `au-term` · 2026-12-11 · base `main` HEAD `842c85a` · read-only audit (C1).
Fichas: `docs/paridad/05-vista-terminal-e-historial.md`, `docs/paridad/06-respuestas-rapidas-comandos-y-launchers.md`.
Verification runs (the 3 allowed): `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_mirror.py tests/test_history_page.py -q` → **15 passed in 1.30s**; `node --test tests/js/history.test.js tests/js/history-cadence.test.js tests/js/dock.test.js` → **37 pass, 0 fail (3.06s)**; `.venv/bin/python -m pytest tests/test_operator_config.py -q` → **40 passed in 0.55s**. All from `hosts/herdr/brain`.

## A. Status

| # | Item (ficha + short label) | State | Evidence |
|---|---|---|---|
| 1 | F05 box1 — tests cover ANSI mirror, connectors, ranking, /view//conversation contracts | DONE | `tests/test_mirror.py` + `tests/test_history_page.py` rerun green today (15 passed); `mirror.py:40-59`; `tools.py:170-171,775-776` (STATUS_RANK + herd sort); `tests/test_view.py` exists (not rerun) |
| 2 | F05 box2 — offset-cursor pagination + client-side dedup | DONE | `history_view.py:39-63` (encode/decode offset cursor), `:100-111` (page slice); `history.js:54-67` `trimBoundaryOverlap`; deviation from turn-boundary cursor honestly recorded in ficha 05:8 |
| 3 | F05 box3 — literal find over loaded history (W2-T7) | DONE | `history.js:72-84` (`findInTurns`, regex-escaped literal, "giu"); `app.js:5826`; mark styles `index.html:1296-1297`; browser `tests/browser/test_history_view.py::test_find_reveals_loaded_turns_and_counts_literal_matches`, `::test_find_updates_after_cursor_paging…` |
| 4 | F05 box4 — adaptive cadence 1.5/5/10 s + SSE recovery (W2-T7) | DONE | `history.js:199-241` (WATCHED=1500/NORMAL=5000/IDLE=10000, ATTENTION_WINDOW=10000, one re-arm point in `setCadence`, one reconcile read on stream-health restore); wiring `app.js:6308-6329`, `7483-7507`; browser `::test_sse_health_recovers_state_reads…`. Ficha's pending sub-decision resolved in code: "watched" = document visible **and** attention event (pointerdown/keydown/wheel, `app.js:6315-6322`) within 10 s while the agent sheet is open |
| 5 | F05 box5 — tool-call card comparison done, gap confirmed | DONE (as comparison) | no `tool_call`/`tool-card`/`exit_code` rendering anywhere in `static/*.js` (grep 2026-12-11); ficha 05:11 recorded the confirmed gap + product decision pending |
| 6 | F05 AC1 — `GET /pane/{id}/mirror`: runs + plain text, clamp, non-blocked panes | DONE | `server.py:2961-2987`; `tools.py:994-1008`; `mirror.py:24-30` (clamp_lines to `MAX_SCREEN_LINES`), `:40-59` (masked runs + text); runs on ANY status (not blocked-gated); tests `tests/test_mirror.py` (rerun green) + browser `tests/browser/test_mirror_view.py` (3 tests) |
| 7 | F05 AC3 — cursor stable to the same frontier turn | PARTIAL | offset cursor (`history_view.py:100-111`) re-serves boundary turns when the transcript grows between pages; mitigated client-side only (`history.js:54-67`). Ficha 05:54/AC3 promised a turn-boundary cursor |
| 8 | F05 AC5 — PWA renders incrementally (≤60 initial, grows) + find covers loaded | DONE | `history.js:31` (`HISTORY_PAGE_LIMIT = 60`); growth via "Cargar más" + `revealHistoryThrough` (`app.js:5877-5954`); find over all held turns (`history.js:173`) |
| 9 | F05 AC8 — /view and /conversation shape kept additive | DONE | `tools.py:1078-1098` (`structured` strictly additive); contract tests exist in `tests/test_view.py` (not rerun; runs budget spent on mirror/history/operator) |
| 10 | F05 design — history rendered with the `reader.py` cache | NOT_DONE | `app.js:5741-5754` `buildHistoryTurn` = plain `textContent` only; the glance window DOES get rendered HTML (`app.js:1507-1529`, `/conversation/{id}/rendered`) — full history does not |
| 11 | F05 Q2 — "¿historial completo también al LLM?" | OBSOLETE (answered in code) | `read_transcript` IS an LLM tool, bounded: `tools.py:3134-3166` (n_turns=10, masked, screen fallback), listed in `TOOLS_SCHEMA` at `tools.py:4396`. Bounded recent turns, not the full paginated history — ficha can close this question |
| 12 | F06 box1 — TOML, mtime reload, per-row validation, row identity, two-tap | DONE | `operator_config.py:573-635` (mtime_ns+size+ino cache, reload_counts), `:240-311` (per-row discard + deterministic id disambiguation); rerun `tests/test_operator_config.py` → 40 passed |
| 13 | F06 box2 — dock catalogs last-valid-wins; launchers+roots fail closed | DONE | exactly implemented: `operator_config.py:612-629` (parse failure → dock keeps `entry.rows`, launchers/roots → `()`); route test `tests/test_operator_routes.py::test_parse_errors_hold_the_dock_catalogs_and_clear_the_launchers` |
| 14 | F06 box3 — limits, preset keys, `no_prompts` | DONE | `herdr.py:56-64` (`SEND_KEY_ALLOWLIST` now 19 keys — arrows/enter/esc/tab/ctrl+u/ctrl+k/digits; broader than the ficha's original 7), `MAX_SEND_KEYS = 8`; `operator_config.py:385-386` enforces the budget |
| 15 | F06 box4 — preset failure localized toast; argv char validation | DONE | `dock.js:204-210` + `t("dock.preset_failed")`; browser `tests/browser/test_operator_dock.py:155` (parametrized locale); argv rejects control chars + U+2028/2029 + bidi (`operator_config.py:201-210,414-418`) |
| 16 | F06 box5 — launcher creation/management from mobile | OBSOLETE | deferred by operator, triage 2026-12-09 (quoted ficha 06:11). Partially superseded since: launcher ROWS are launchable from the PWA "New" sheet (`app.js:10934-11144`), but editing the TOML from mobile stays deferred |
| 17 | F06 AC4 — PageUp/Home/End/Delete/C-c rejected at load | DONE | containment via allowlist: `operator_config.py:380-384` ("outside the send-key allowlist" → row discarded with warning); none of those keys is in `herdr.py:56-60`; load-time warning `operator_config.py:633-634` |
| 18 | F06 AC6 — launchers never exposed to the LLM | DONE | `tools.py:3368-3388` ("NOT exposed to the LLM… stays out of TOOLS_SCHEMA"); `TOOLS_SCHEMA` `tools.py:4366-4878` contains no launch/preset entry (verified by listing tool names) |
| 19 | F06 AC7 — `confirm`/`danger` rows need a second tap | PARTIAL | launchers: `no_prompts` two-tap arm done (`dock.js:80-83,170-189`; 409 re-arm `server.py:4952-4972`; browser `::test_no_prompts_launcher_needs_two_taps`, `::test_confirmation_required_409_re_arms_the_row`). Commands: NO `confirm` field accepted (`operator_config.py:354`); presets: NO `danger` field (`operator_config.py:393`) — both exist in the reference (ficha 06:37-38) |
| 20 | F06 AC8 — command space-hint fills composer; palette with search | PARTIAL | space-hint fill works (`dock.js:75-78` `commandAction`; browser `::test_command_with_trailing_space_only_fills`). NO search in the command surface (plain button rows) and NO "/" composer autocomplete — both proposed in the ficha design (06:57) and present in Collie's palette |
| 21 | F06 design — chord grammar extension (shift+tab / alt+arrows / F1–F12 / single char) | NOT_DONE | presets are confined to `SEND_KEY_ALLOWLIST` (`operator_config.py:382-384`); no shift/alt/F-key spelling anywhere (`herdr.py:56-60`, `_normalize_preset_key` `operator_config.py:359-364` only maps escape→esc) |
| 22 | F06 Q1 — launchers also start agent sessions? | DONE (answered) | launchers start SHELL tabs only (`tools.py:3377-3380`); agent sessions live in the separate, richer `/session/new` flow with `roots.toml` (`server.py:5046-5094`) — a deliberate superset of the reference |
| 23 | F06 Q2 — `scope` by session-id | NOT_DONE | `for_pane` matches agent family only (`operator_config.py:663-682`) |
| 24 | F06 Q3 — dock replaces composer on blocked panes | NOT_DONE | dock renders regardless of pane status (`app.js:11702-11713`); quick replies ride the composer's verified reply path incl. receipt flow (`app.js:11667-11670`) |

Totals: DONE 15 · PARTIAL 3 · NOT_DONE 4 · EXTERNAL 0 · OBSOLETE 2 · UNVERIFIED 0

## B. Done but weak

1. **History tab renders raw text; the glance renders rich HTML** — `buildHistoryTurn` is `textContent`-only (`app.js:5741-5754`) while the same transcript's recent window gets server-rendered HTML (`app.js:1507-1529`). The ficha design said "render con el caché existente de reader.py" (ficha 05:55). Markdown/code-heavy turns become unreadable walls on a phone, and the two reading views look inconsistent. Fix: serve a rendered variant of /history (or render client-side) with raw-text fallback. Size M.

2. **Terminal tab has no scrollback; `/screen` has no PWA consumer** — the mirror reads only the visible viewport, clamped to 60 lines (`tools.py:994-1008`, `herdr.py:385-391` source="visible", `mirror.py:21`); `/screen` serves ~120 scrollback lines (`tools.py:913-939`) but zero static JS references it (grep 2026-12-11). Collie shows full scrollback in its mirror. Whatever scrolled past the last 60 lines is unreachable from the phone. Fix: an "older lines" loader in the terminal tab consuming `/screen` as runs. Size M.

3. **Key presets cannot express the reference grammar** — presets are confined to the 19-key `SEND_KEY_ALLOWLIST` (`operator_config.py:382-384`, `herdr.py:56-60`): no `shift+tab`, no alt+arrows, no F1–F12, no space. Collie's base keyboard includes F1–F12 + modifiers (ficha 06:37) and the design explicitly proposed extending the grammar (ficha 06:53). The single most common harness chord (shift+tab) is impossible as a preset. Fix: verify herdr's accepted spellings, extend allowlist + `_normalize_preset_key`. Size M.

4. **`confirm`/`danger` exist only for launchers** — commands accept no `confirm` field and presets no `danger` field (`operator_config.py:354,393`); the reference supports both (ficha 06:37-38). A preset mis-tap sends keys to a live pane on the first tap (only a failure toast afterwards, `dock.js:204-210`). Fix: add the fields + reuse the dock's arm state. Size S.

5. **Offset cursor is not growth-stable** — a transcript that grows between page fetches re-serves boundary turns (`history_view.py:100-111`); correctness rests on the client trim (`history.js:54-67`), and any non-brain client of `/history` sees duplicates. Ficha 05 AC3 promised a turn-boundary cursor. Fix: key the cursor on the newest-served turn boundary (versioned payload keeps it opaque). Size M.

6. **Structured tool-call cards still absent** — 0 matches for tool-call rendering in `static/history.js`/`app.js` (grep 2026-12-11); Collie renders 10 typed cards with diffs and exit codes (ficha 05:11, verified 2026-12-10). For codex/opencode-heavy sessions, history is a stream of narration fragments. Blocked on the recorded product decision. Size L (after the decision).

7. **Dock catalog refetches only on pane/family change** — `dock.js:243-244` and `app.js:11702-11713` (key = family|pane): a TOML edit mid-session is invisible until the operator switches panes; no refresh affordance and no `/events`-driven invalidation. Fix: refetch on agent-sheet open or on a config-changed event. Size S.

8. **Find covers only loaded pages, silently** — `findInTurns` runs over held turns (`history.js:173`); the count display never tells the operator that older, unloaded pages may contain more hits (Collie's fetch-all makes find total). The find-jump reveal (`app.js:5802-5809`) only reaches loaded turns. Fix: a "keep searching older pages" affordance on find. Size S.

## C. Gaps vs Collie not built

**(1) Not implemented**
- Scrollback surface in the terminal tab (B-2).
- Command palette search + "/" composer autocomplete with descriptions (A-20; ficha 06:57).
- `confirm` field on commands, `danger` on key presets (A-19; ficha 06:37-38).
- Extended chord grammar: shift+tab / alt+arrows / F1–F12 / single char (A-21; ficha 06:53).
- Turn-boundary history cursor (A-7; ficha 05:54, AC3).
- Reader rendering for full-history turns (A-10; ficha 05:55).
- Typed tool-call cards (A-5/B-6) — awaiting the recorded product decision (ficha 05:11).
- `scope` by session-id (A-23; ficha 06 Q2).

**(2) Implemented but unvalidated externally**
- Adaptive cadence and SSE recovery: browser-harness-tested (`test_history_view.py::test_sse_health_recovers…`) but never observed on a real phone over a real network.
- Mirror ANSI fidelity (truecolor/bold/reverse) is unit-tested (`tests/test_mirror.py`, `tests/test_view_ansi.py`); fidelity against live harness output on a real device is unverified.
- Remote crew proxying of `/history` and `/pane/{id}/mirror` (`server.py:2784-2792`, `2975-2980`, S7): code + tests exist; no second-machine validation.
- Launcher launch from the phone: browser-tested (`test_operator_dock.py`), not validated on a real device.

**(3) Deferred by operator decision**
- Launcher creation/management from mobile — triage 2026-12-09, quoted verbatim in ficha 06:11 («Launcher y creación de worktrees desde móvil (§4): pospuesto explícitamente»). Reopenable on request.

**Ficha open questions — de-facto answers** (fichas can be updated): F05 Q1 render cache → answered NO (plain text, A-10); F05 Q2 history→LLM → answered YES-bounded (`read_transcript`, 10 turns, A-11); F05 Q3 fast cadence without SSE → answered NO (`history.js:206`: `!healthy → NORMAL`, 5 s); F06 Q1/Q2/Q3 → A-22/23/24.

## D. UI/UX notes

- **i18n inconsistency in the reading views**: history/glance turn role labels are hardcoded Spanish — "tú"/"agente" (`app.js:5746`, `app.js:6053`) and "ver más"/"ver menos" (`app.js:6062-6067`) — while the rest of the shell is i18n-driven (`data-i18n` attributes throughout `index.html`; the dock uses `t()`). English-locale users get mixed-language reading views.
- The history pager "Cargar más" is a full-width button (`index.html:4061`) — good touch target; terminal tools (wrap/scroll-bottom, `index.html:4074-4075`) are small text buttons with aria-labels but compact hit areas on a phone (not measured — no browser against the live service per C1).
- Good states: dedicated empty states for history, glance and mirror (`index.html:4064-4065,4080`); find bar with count as `role="status"` + prev/next (`index.html:4054-4059`); wrap preference persists via localStorage (`app.js:6011-6027`); mirror auto-scroll only when already at bottom (`app.js:5993-6000`).
- The dock sits directly above the reply area (`index.html:3996` context) — correct placement; it is hidden when empty or when the endpoint 404s (`dock.js:250-263`), and injection-looking labels render literally (`tests/browser/test_operator_dock.py::test_injection_looking_labels_render_literally`).

## E. Proposed next-roadmap units

1. **Terminal scrollback loader** — goal: reveal older styled lines from the terminal tab. Files: `history.js` (URL builder), `app.js` (terminal tab), `index.html`, tests. Size M. Risk: none (read-only). Acceptance: browser test loads N older runs below the visible window; hidden-tab fetch gating preserved.
2. **Preset chord grammar extension** — goal: shift+tab / alt+arrows / F1–F12 presets. Files: `herdr.py` (allowlist after probing herdr's accepted spellings), `operator_config.py` (`_normalize_preset_key`), `dock.js`. Size M. Risk: contracts (keys reach live terminals; keep allowlist containment + load-time rejection). Acceptance: a `shift+tab` preset loads and sends; `PageUp` still discards the row with a load warning.
3. **Reader rendering for history turns** — goal: rendered HTML for history like the glance. Files: `server.py` (additive rendered fields or variant), `history_view.py`, `app.js`, tests. Size M/L. Risk: contracts (strictly additive fields; raw-text fallback kept). Acceptance: browser test shows formatted code block in history; plain text still renders when renderer fails.
4. **`confirm`/`danger` fields** — goal: per-row two-tap for commands and presets. Files: `operator_config.py`, `server.py` (`/operator/preset` arm/confirm), `dock.js`. Size S. Risk: none beyond keys (reuse the launcher arm pattern). Acceptance: browser test: danger preset needs two taps, first tap sends nothing; unknown-field rejection unchanged.
5. **Turn-boundary cursor** — goal: growth-stable pages without client-side trimming. Files: `history_view.py` (versioned cursor payload), readers' boundary reads, `history.js`. Size M. Risk: contracts (cursor is opaque; version the payload). Acceptance: test appends turns between pages and asserts no dup/skip server-side alone.
6. **Command palette search / "/" autocomplete** — goal: searchable commands with descriptions. Files: `dock.js`, `app.js`, `index.html`, `i18n.js`. Size S/M. Risk: none. Acceptance: typing "/" in the composer lists commands; selecting a space-hint row fills without sending.
