# PN-09 — Mux and crew in the interface

Objective: the PWA explains the active multiplexer (capabilities, dead child localized), shows
`host` on remote events, and consumes the `?h=<member>` push deep link.
Branch `feat/pn-09-mux-crew-ui` · Worktree `~/Code/personal/agent-tts-worktrees/pn-09-mux-crew-ui`
(base `main` @ `a7698fa`) · Test runner: `node --test tests/js/` + `python -m pytest`
(isolate HOME/TMPDIR per `_COMMON.md`; browser files with `--browser-channel chrome`).
Delivery: work-unit slices (S1+S2 / S3 / S4 alone) left COMMIT-READY but UNCOMMITTED
(work window active — the lead commits after 19:00).

## Specs (verbatim from the brief)

- **S1 — The sheet explains the multiplexer, it does not just list spaces.** The PWA reads the additive `mux` object from `/state` (no new boot-time fetch: it rides the response the PWA already polls) and, in the spaces/sessions sheet, shows a localized, non-error explanation of what the active multiplexer cannot do, derived from `capabilities` (for example history or scrollback not available on a tmux-only composite). When `mux` is absent (older server, solo herdr with nothing to say) nothing is rendered and nothing breaks. Capability keys the PWA does not know are ignored, never shown raw.
- **S2 — A dead mux child is localized and named.** A pane whose `agent_status` is `unreachable` renders a localized chip with its own chip class (for example «sin conexión (tmux)» / "offline (tmux)", naming the child when `mux.children` identifies it), and the sheet names the unreachable child with a plain explanation. The raw English `unreachable` is never painted. The existing crew-peer path (`herd.peer_unreachable`) keeps behaving exactly as today.
- **S3 — `host` is visible on remote events.** SSE announcements and push-driven UI that carry `host` show which machine the event came from (a compact host label on the row/toast, ≥44 px for any new control); events without `host` render byte-for-byte as today. `host` is treated as untrusted text (set with `textContent`, never `innerHTML`).
- **S4 — `?h=<member>` deep link.** When a push payload carries `host`, the service worker click plan opens `/?pane_id=<id>&h=<member>` (additive; a payload without `host` produces exactly today's URL). The PWA boot consumes `h` together with `pane_id` once (removed from the URL after handling, same discipline as the existing `pane_id` and `gate` links). An unknown or unreachable host shows an honest localized message and sends nothing. A tap only focuses or opens the PWA; nothing is approved, rejected or sent by the tap. No credential enters the service worker or any URL.
- **S5 — Strings, sizes, digests, traffic.** Every new user-facing string exists in `es` and `en`; every new control is ≥44 px at 390×844 (Playwright `boundingClientRect`); every served static file you edit gets its SHA-256 re-pinned in `tests/browser/test_karaoke_harness.py` (`sw.js` excepted); any new boot-time fetch needs a default route in `tests/browser/conftest.py` or loads on demand (prefer none).
- **S6 — Contracts additive, nothing else moves.** A new PWA tolerates an older server (no `mux`, no `host`) and an older installed PWA keeps working against the current server; pairing guard, push payload credential-freeness and everything outside the surfaces are untouched; differential on the existing herd-sheet, push, approval and deep-link harnesses (previous behavior of `?pane_id=` and `?gate=` pinned unchanged).

## Tasks

| ID | Spec | Route | Status | Evidence |
|----|------|-------|--------|----------|
| T1 | S1 | inline | done | `@mux-pure` `muxCapsModel()` + `#conv-mux` note (on-open `/state`); JS RED→GREEN + browser `test_mux_note_*` |
| T2 | S2 | inline | done | `status.unreachable` chip + child name, `mux-child:` rows, CSS classes; JS + browser green |
| T3 | S3 | inline | done | announcer `showToast` host-prefix wrapper (`herd.host_prefix`); JS pins green; row chip pre-existing |
| T4 | S4 | inline | done | sw.js `data.host` + `&h=` plan (`hostId`), `deepLinkHost`/`applyPaneDeepLink` boot validation; JS + browser green |
| T5 | S5 | inline | done | 16 new keys in es+en (corrected from the originally recorded "19" — see L5); digests re-pinned (`/`, `/app.js`, `/herd-sheet.js`, both i18n); `/state` default route in conftest; no new controls (no 44px targets needed) |
| T6 | S6 | inline | done | differential: full JS 1145 pass, unit/API 6111 pass, browser herd/deep-link/spaces/digests/pn22 36 pass |

## Verification (commands and observed results, 2026-12-15)

All test runs used the `_COMMON.md` isolation rule (`HOME`, `TMPDIR`,
`HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` on a fresh
`mktemp -d` under `/tmp/pn09-*`, removed in the same invocation) and
`PLAYWRIGHT_BROWSERS_PATH=/home/bruno/.cache/ms-playwright` for browser
files, with `--browser-channel chrome` (no browsers installed).

- `node --test tests/js/pn09-mux-ui.test.js tests/js/pn09-host-deeplink.test.js tests/js/pn09-host-toast.test.js`: **35 pass, 0 fail** (RED observed first: 16 failures before implementation).
- `node --test tests/js/`: **1145 pass, 0 fail** (baseline all green; +37 net tests; two pins in `push-deeplink-wiring.test.js` updated to the moved applier shape, intent preserved — see L3).
- `uv run --extra dev python -m pytest tests/browser/test_pn09_mux_host_ui.py --browser-channel chrome -q`: **9 passed**.
- `uv run --extra dev python -m pytest tests/browser/test_crew_herd_pwa.py tests/browser/test_push_gate_deeplink.py tests/browser/test_conv_sheet_spaces_layout.py tests/browser/test_karaoke_harness.py tests/browser/test_pn22_differential.py --browser-channel chrome -q`: **36 passed** (differential on the existing harnesses; digests match the re-pinned bytes).
- `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: **6111 passed, 2 skipped, 1 warning** in 183.68s.
- `tests/browser/test_sw_offline.py`: NOT run — not a touched harness; the brief notes it may fail on the base for the Playwright-cache reason.

## Verdict per S#

- **S1 — done.** The sheet reads the additive `mux` from `/state` fetched ON OPEN (never at boot — one read per open, asserted in the browser test), renders the localized non-error explanation (`mux.active` title + `mux.no_*` lines) derived from `capabilities.supported` over a CLOSED vocabulary; absent/malformed mux or a fully-capable herdr renders nothing; unknown capability keys can never render raw (pinned).
- **S2 — done.** `agent_status: "unreachable"` renders the localized chip «sin conexión (tmux)» / "offline (tmux)" with its own `.cr-status.unreachable` / `.st.unreachable` classes; the child is named from the pane-id origin prefix or the snapshot's unreachable child, never guessed; the sheet adds one `mux-child:<name>` informational row with a plain explanation; the raw English string is never painted (pinned); the crew-peer `herd.peer_unreachable` path renders unchanged alongside (browser-differential green).
- **S3 — done (with one surface boundary).** SSE/push-driven announcement toasts carrying `host` show the compact `[host]` label through the announcer's own `showToast` seam (plain text via `herd.host_prefix`, cleared after every dispatch — events without `host` render byte-for-byte as today); the sheet row half is the pre-existing `.cr-host` chip (untouched, differential green). **Gap:** the in-call playback toasts render inside `call-engine.js` (NOT in this worker's surfaces) and keep their current rendering there. `textContent` only — no `innerHTML` anywhere on the paths (pinned).
- **S4 — done.** `pushNotificationOptions` carries `host` additively; the click plan opens `/?pane_id=<id>&h=<member>` (+`hostId` on the plan) only when the payload carries host — without it the plan is `deepEqual`-pinned byte-identical to today; gate taps unchanged. The boot consumes `h` together with `pane_id` in ONE `replaceState`, waits bounded (10s) for a REAL `/herd` answer, and an unknown/unreachable/unverifiable host gets the honest localized toast (`push.host_unknown` / `push.host_unreachable` / `push.host_unverified`) with NOTHING sent (no publish POST — asserted in the browser); a known host selects the qualified pane through the ordinary flow; the URL is cleaned either way; a tap only focuses/opens (worker contract unchanged); no credential enters the worker or any URL (`h` is a peer name).
- **S5 — done.** All 16 new user-facing strings exist in `es` and `en` (pinned; the count was
  originally misrecorded as 19 — corrected by PN-43 S5, see L5); no new interactive controls (note block and mux-child rows are non-interactive text — nothing to measure at 44px; the existing 44px spaces chips are untouched and their layout file passed); served-file digests re-pinned in `tests/browser/test_karaoke_harness.py` (`/`, `/app.js`, `/herd-sheet.js`, `/i18n/es.js`, `/i18n/en.js`; `sw.js` excepted); no new boot-time fetch (the `/state` read is on sheet-open, and its fail-soft default route landed in `tests/browser/conftest.py` together with the `h` deep-link navigation allowance).
- **S6 — done.** New PWA tolerates an older server (absent `mux`, absent `host` — browser-pinned); an older PWA ignores the additive fields (payloads are additive; non-host click plans `deepEqual`-pinned); pairing guard and push payload credential-freeness untouched (unit suite green); differential on herd-sheet, push, approval, deep-link and PN-22 harnesses green; previous `?pane_id=`/`?gate=` behavior pinned unchanged (browser + structural).

## Gaps / pending

- **Verifier pending**: no fresh read-only verifier could be launched inside this session; per the dossier the lead dispatches one. Verdicts above are this worker's own check evidence, NOT an independent verdict.
- **S3 in-call boundary** (recorded above): call-engine.js is off-surface.
- **Cockpit.js:66-71** duplicated variable block: NOT touched (per brief).
- Everything is COMMIT-READY but **UNCOMMITTED** (work window open until 19:00; C8). Suggested slices when the lead commits: (1) S1+S2 (herd-sheet mux note + chip + rows, i18n, index.html CSS, conftest, JS/browser tests, digests), (2) S3 (announcer wrapper + key + toast pins), (3) S4 alone (sw.js click plan + boot applier + deep-link tests + conftest `h` allowance + digests — note the digest pins span slices; commit S4 last).

## Log

- **L1** (2026-12-15, dossier): Operator launched PN-09 explicitly ("lanzalo"); the brief's defaults
  ARE the approved plan. Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-09-mux-crew-ui`,
  branch `feat/pn-09-mux-crew-ui`, base `main` @ `a7698fa`. Contracts: C1 single worker in `static/`;
  C4 fail-closed + masking; C5 additive payloads; C6 the `?h=` commit goes alone; C7 ODD mandatory;
  C8 no push, no service restart, no merge. Work window active (Tue ~16:5x): NOTHING is committed
  until 19:00 — leave commit-ready and say so in the report. Independent verifier mandatory; if a
  fresh read-only one cannot run in this session, report "verifier pending" and the lead dispatches one.
  Never start a live call or press #call-btn. PN-22 split: herd/sheet code lives in `herd-sheet.js`
  (NOT app.js); the duplicated variable block at `cockpit.js:66-71` is cosmetic and NOT ours — do not touch.
- **L2** (2026-12-15, in-scope design decision, recorded per dossier §3 "resolve in-scope technical
  details yourself"): S1's parenthetical "(no new boot-time fetch: it rides the response the PWA
  already polls)" cannot hold literally — the PWA today polls `/herd`, `/view`, `/conversation`,
  `/screen`, `/hook/permissions`; none carries `mux` (only `/state` and the on-open `/session/roots`
  summary do), and `server.py` is NOT this worker's surface (C1). Resolution: the sheet fetches
  `/state` ON DEMAND when the conversation sheet opens (the same discipline `refreshSpaces` uses for
  `/session/roots` — "loads on demand", allowed by S5), zero new boot-time traffic, and the fetched
  `mux` snapshot (children reachability + capabilities) feeds both the S1 note and S2's child naming.
  The `/state` fetch gets a fail-soft default route in `tests/browser/conftest.py` (older-server
  stance: no `mux` key), which S5's conftest clause explicitly allows.
- **L3** (2026-12-15, differential-visible test update): `tests/js/push-deeplink-wiring.test.js`
  had two structural pins reading the boot's inline `var linked = deepLinkPane();` branch. The boot
  now routes through the host-aware `applyPaneDeepLink()` (S4), so those two pins were re-anchored to
  the applier shape with the SAME intent (applied after the shared-context adopt, before the first
  refreshState; URL cleaned before any selection). Behavior of a plain `?pane_id=` link is unchanged
  and browser-pinned (`test_plain_pane_link_keeps_its_boot_behavior`).
- **L4** (2026-12-15, conftest navigation allowance): the harness fail-closed allowlist for bare-index
  navigations gained `h` next to `gate`/`pane_id` (a `?h=` cold start is the shell, exactly like the
  pre-existing deep links; anything else stays blocked). Without it every `?h=` cold start is
  `ERR_BLOCKED_BY_CLIENT` in all harnesses.
- **L5** (2026-12-15, PN-43 S5 doc correction): the key count in T5 and the S5 verdict said
  "19 new keys"; the real PN-09 key set is 16 (re-verified by PN-43 against base `a7698fa`:
  16 added keys in es, 16 in en, identical sets). Corrected in place — content unchanged
  otherwise.
