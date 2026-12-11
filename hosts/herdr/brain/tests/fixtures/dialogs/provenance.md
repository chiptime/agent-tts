# Dialog fixture provenance

Synthesized fixtures in this folder were authored by hand in each
harness's layout. The model-picker fixtures added by parity-f7d (S2)
are DIFFERENT: they are derived from REAL captures of the reference
product's corpus (ANSI escapes stripped, leading context trimmed to
the picker's own region, interior bytes untouched).

| Fixture | Derived from (reference capture) |
|---|---|
| `claude-multi-eleven.txt` | Synthetic-derived from `claude-multi.txt`: checkbox rows expanded to eleven and labels replaced for the multi-digit refusal regression; not a real capture. |
| `claude-multi-v2-eleven.txt` | Synthetic-derived from `claude-multi-v21328.txt`: eleven numbered boxes, synthetic labels and omitted descriptions; not a real capture. |
| `claude-model-picker.txt` | `web/src/fixtures/panes/claude--menu-model-picker.txt` (Claude Code `/model` list) |
| `claude-model-picker-moved.txt` | `web/src/fixtures/panes/claude--menu-model-picker-moved.txt` |
| `claude-switch-model-yes.txt` | `web/src/fixtures/panes/claude--v2289-switch-model-yes.txt` (Claude Code 2.1.289 "Switch model?" confirmation, pointer on row 1) |
| `claude-switch-model-no.txt` | `web/src/fixtures/panes/claude--v2289-switch-model-no.txt` (pointer on row 2) |
| `grok-model-picker.txt` | `web/src/fixtures/panes/grok--model-picker.txt` |
| `grok-model-picker-moved.txt` | `web/src/fixtures/panes/grok--model-picker-moved.txt` |
| `omp-switch-model.txt` | `web/src/fixtures/panes/omp--v18-4-switch.txt` (omp 18.4 `/switch` compact model picker) |
| `opencode-models-picker.txt` | LIVE capture 2026-11-19, opencode 1.19.5 (this machine, real pane): the `/models` composer command opens the `Select model` modal. Same derivation, kept from the `Select model` title row. The modal has no box borders: the underlying TUI's text bleeds at both margins (``┃ /mode``, ``commands``) and the `ON` default-model badge sits outside it — interior bytes untouched. The `●` row is the CURRENT model; the pointer is ANSI paint, invisible here. |
| `opencode-models-picker-over-chat.txt` | LIVE capture 2026-11-19, opencode 1.19.5 (this machine, real pane WITH a running chat): the same `/models` modal floating MID-SCREEN over existing conversation text — chat bleeds LEFT of every modal column and the MCP status list bleeds RIGHT of it, so the grammar must anchor by COLUMN (the title/footer column window), never by clean rows. Same derivation, kept from the `Select model` title row. |
| `opencode-models-search-wide.ansi` | LIVE capture 2026-11-19, opencode 1.19.5 (scratch tmux pane, 160x50, the operator's own config; `tmux capture-pane -p -e` after typing `GLM 5.3` into Search, no Enter sent): the FILTERED wide shape — no group headers, the provider in its own right-hand column, and the POINTER as paint (`48;2;250;178;131` on the first row, `GLM 5.3 Flash`, ahead of the exact `GLM-5.3` rows: opencode ranks free models and favourites first). The scratch path in the status row is replaced by `~/project`. |
| `opencode-variant-picker.ansi` | LIVE capture 2026-11-19, opencode 1.19.5 (same scratch pane; `tmux capture-pane -p -e` after ctrl+p → "Switch model variant" on `GLM-5.3 Highspeed`, no Enter sent): the `Select variant` list opencode also opens right after a model switch whose variants do not hold the current one. Title + `esc` hint, `Search`, `Default/low/high/max`, the pointer as paint on `Default`, NO footer; the composer under it already names the new model. Scratch path replaced by `~/project`. |
| `hermes-approval.txt` | `web/src/fixtures/panes/hermes--approval.txt` (Hermes Agent v0.22.2 classic CLI dangerous-command approval, `❯` on Allow once) |
| `hermes-approval-moved.txt` | `web/src/fixtures/panes/hermes--approval-moved.txt` (the same panel after Down, `❯` on Allow for this session) |
| `hermes-approval-long.txt` | `web/src/fixtures/panes/hermes--approval-long.txt` (a 120-character command wrapped to three rows; `5. Show full command` present) |
| `hermes-approval-long-full.txt` | `web/src/fixtures/panes/hermes--approval-long-full.txt` (after `5`: the Show-full row gone, `❯` on Deny) |
| `cursor-permission-shell.txt` | `web/src/fixtures/panes/cursor--permission-shell.txt` (Cursor Agent 2026.10.14 shell-command approval) |
| `cursor-ask-question.txt` | `web/src/fixtures/panes/cursor--ask-question.txt` (Cursor Agent 2026.10.14 agent question box, `›` on the first option) |
| `claude-multi-v21328.txt` | LIVE capture 2026-11-26, Claude Code v2.1.328 (real pane `w11:p1X`, this machine; raw ANSI in `odd/roadmaps/parity-post/briefs/claude-multi-v21328.ansi`): the AskUserQuestion MULTI-select — tab header `←  ☐ Pruebas  ✔ Submit  →`, numbered `[ ]` rows with each description on its OWN row, the UNNUMBERED bold `Submit` row, the `───` rule with `5. Chat about this` outside the block, footer `Enter to select · ↑/↓ to navigate · Esc to cancel` (the single-select's own phrase). ANSI-stripped, kept from the tab header to the footer (interior bytes untouched); the rule + chat row stay on purpose — they are the tail traps the grammar must not claim. |
| `claude-single-v21328.txt`, `claude-single-v21328-wrapped-desc.txt` (DERIVED), `claude-single-v21328-no-desc.txt` (DERIVED) | LIVE capture 2026-12-11, Claude Code v2.1.341 (the operator's real session; raw ANSI in `odd/roadmaps/parity-close/briefs/claude-single-v21328.ansi`): the AskUserQuestion SINGLE-select — the `───` rule, the `Ask · Siguiente paso` header frame (NOT carried by the model — parity with the multi header), the question `¿Qué quieres hacer a continuación con agent-tts?`, 4 numbered rows (`Revisar tests (Recomendado)` / `Cerrar roadmap parity-close` / `Otra cosa` / `Type something else` — the free-text literal WITHOUT the trailing period) with each description on its OWN row, footer `↑/↓ to navigate · enter to select · esc to cancel`. ANSI-stripped, kept from the rule to the footer (interior bytes untouched). The two DERIVED variants come FROM this capture: `-wrapped-desc` wraps option 1's description over two rows; `-no-desc` removes the three description rows (the descriptions-optional shape the multi already pins). |
| `agy-model-picker.txt`, `agy-model-picker-moved.txt` | LIVE capture 2026-11-26, Antigravity CLI (agy) 1.5.18 (disposable scratch tmux session under `/tmp/opencode` on this machine, operator-authorized; raw capture in `odd/roadmaps/parity-post/briefs/agy-model-picker.txt`/`-moved.txt`, ANSI-stripped `.txt` form): the `/model` picker — `Switch Model` title, `Search:` row with its own `─` underline, UNNUMBERED family rows with the pointer `>` in column 0, one wide-gap `(current)` mark, the `Effort ◂ … ▸` slider with its scale and description rows, and the single footer `Keyboard: ↑/↓ Navigate  ←/→ Effort  enter Select  esc Go Back`. The second capture is the same panel after one Down (pointer on `Gemini 4 Carbon`, the slider follows the row's effort scale). Kept from the `Switch Model` title to the quota statusline (interior bytes untouched; the login banner above and the composer above it were trimmed; the account line of the capture is `user@example.com`, already sanitized). The statusline below the footer stays ON PURPOSE — it churns every read (quota countdown) and must never claim, nor destabilize, the picker's identity. |
| `agy-model-picker-orchestrator.txt`, `agy-model-picker-single-effort.txt`, `agy-model-picker-search-filtered.txt` | LIVE observations 2026-11-30, Antigravity CLI (agy) 1.5.20 (real session, recorded in the POST-09 fix dossier; exact raw bytes unavailable, so these are faithful RECONSTRUCTIONS on the 1.5.18 fixture's layout, interior row bytes from the 1.5.18 capture untouched): the three panel shapes 1.5.20 adds BELOW the family rows, which the old detector fail-closed on. (1) `-orchestrator`: the pointer ON `Orchestrator` replaces the Effort slider with the two-row Planner/Executor section (`▸ Planner …` / `  Executor …`, verbatim from the live record) and the footer gains `←/→ Planner  tab Next Field`. (2) `-single-effort`: the pointer ON `GPT-OSS 120B (Medium)` paints NO section at all and the footer drops the `←/→ Effort` hint. (3) `-search-filtered`: after typing `Hydrogen` into Search the list collapses to ONE row `> Gemini 4 Hydrogen (current)` — a SINGLE space before `(current)`, unlike the unfiltered wide gap — and the footer's tail becomes `esc Clear search`. All three stay claimable by the SAME grammar: the fingerprint covers ONLY the title + family rows, never the section below them nor the footer. |

Derivation: `re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\r", "", raw)`
then keep from the picker's first own row (the `▔` modal edge, the
`─N─` count rule, the `╭─ Switch Model` box top, or the `Select
model` title) to the end, with the trailing blank run dropped. The
hermes approval panels keep from the panel's own `╭` box top (the
transcript above is cut); the cursor dialogs keep from the dialog's
own first row (the full-width rule over the statusline row, or the
`┌` box top). The hermes captures' lab path token is renamed to a
same-length neutral one (`refcap`), so every wrap position inside the
wide command rows is unchanged. This
mirrors what brain's styled wide read hands the adapters
(escape-stripped text).

The interaction contract these fixtures pin (ADR 0009): a model
picker is answered with ARROWS + Enter, NEVER with a digit — in these
lists a digit confirms and rewrites the default model.

## Generic menu family (T10/S11)

Derived like the parity-f7d rows above: real captures of the
reference product's corpus, ANSI escapes stripped, leading context
trimmed to the last rows of the screen (the tail anchoring the
detection is what matters), interior bytes untouched. No live harness
capture was possible in this unit (no network / no credentials —
common rule), so the row names the reference capture each fixture
derives from.

| Fixture | Derived from (reference capture) | Shape it pins |
|---|---|---|
| `claude-menu-effort-slider.txt` | `claude-lab--menu-effort-slider--w82.txt` (Claude Code `/effort`) | `─` rule region top, titled panel, footer `←/→ to adjust · Enter to confirm · s for this session only · Esc to cancel` — the `s` hint is `for`-form (validates the group, yields no action) and `←/→` is skipped (footer row is outside the body scan) |
| `claude-menu-effort-slider-wrapped.txt` | `claude--menu-effort-slider--w40-ultracode.txt` | the TERMINAL soft-wrap: the footer's last word starts at column 0 because the row above had no room; the group must join BEFORE parsing |
| `claude-menu-config-panel.txt` | `claude-lab--menu-config-panel--w82.txt` (Claude Code `/config`) | tall modal whose region top is its `─` rule (tabs row + boxed search inside the region); footer `Type to filter · Enter/↓ to select · ↑ to tabs · Esc to clear` — compound `Enter/↓` skipped |
| `claude-menu-rewind.txt` | `claude-lab--menu-rewind--w82.txt` (Claude Code `/rewind`) | `▔` modal edge (region top), pointer row inside, footer `Enter to continue · Esc to cancel` |
| `claude-menu-resume-picker.txt` | `claude-lab--menu-resume-picker--w83.txt` (Claude Code `/resume`) | `▔` edge, boxed search, session rows; footer names `Ctrl+A`/`Ctrl+B`/`Ctrl+R`/`Space`/`Type` — every one OUTSIDE the guarded dialect, so the only button is `Esc` |
| `claude-menu-status-screen.txt` | `claude-lab--menu-status-screen--w82.txt` (Claude Code `/status`) | NEGATIVE: a single `Esc to cancel` footer and NO `▔` edge anywhere — one hint is never a claim |
| `claude-live-composer.txt` | `claude-lab--statusline-3row--w82.txt` | NEGATIVE: a live composer at the tail (`─` rule / `❯` draft / `─` rule sandwich under a hint-like statusline row) must never become a menu |
| `claude-menu-marketplaces.txt` | `claude--v2283-fullscreen-plugin-marketplaces-add--w82.txt` (Claude Code 2.1.283 plugin marketplaces panel) | the letter recipe: footer `Enter to select · u to update · d to remove · Esc to go back` — TWO lowercase letters the footer itself names (`u`/`d`), the narrow S3 channel's real capture |
