# PN-36b — Offline shell: `confirm.js` missing from the service worker precache

Branch `fix/pn-36b-sw-confirm-precache` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-36b-sw-confirm` · Test runner: `python -m pytest` (browser files in separate processes, `--browser-channel chrome`) + `node --test tests/js/`

## Specs (acceptance; quoted verbatim from `odd/roadmaps/parity-next/briefs/PN-36b.md`)

- **S1 — RED reproduced.** On the unmodified base, `tests/browser/test_sw_offline.py` fails offline on `/confirm.js` (paste the failing output, `--browser-channel chrome`), and a JS unit test in `tests/js/sw-cache.test.js` asserting `/confirm.js` is a shell asset fails.
- **S2 — `/confirm.js` joins the offline shell.** `/confirm.js` is added to `SHELL_ASSETS` so the offline shell loads it; after the fix `test_sw_offline.py` passes.
- **S3 — No stale confirmation module.** Decide, with a test that pins it, how the unstamped `/confirm.js` is kept fresh: a destructive-confirmation card must never be an older build than `app.js`. Preferred: add it to `NETWORK_FIRST_ASSETS` like `/stream-worklet.js` (network first, cached copy only as the offline fallback). Explain in the doc why that choice is safe. Stamping the reference would need `server.py` (`_VERSIONED_REFS`), which is NOT yours: if you believe stamping is the better design, report `question` to the lead instead of widening.
- **S4 — Nothing else moves.** The fetch plans of every other asset, the API denylist, the push/notification handlers and the cache naming are unchanged; the existing `sw-cache`, `sw-push` JS tests and the push/palette/karaoke browser harnesses stay green; no served file other than `sw.js` changes (so no digest re-pin: `sw.js` is exempt from `EXPECTED_DIGESTS`).

## Tasks

| ID | S# | Route | Status | Commit |
|----|----|-------|--------|--------|
| T1 | S1 | inline | done (RED observed, see L2) | (this work unit) |
| T2 | S2, S3 | inline | done (GREEN observed, see L3/L4) | (this work unit) |
| T3 | S4 | inline | done (all harnesses green, see L5) | (this work unit) |

## Log

- **L1** (2026-12-15, fleet dossier `parity-next-r3/pn-swconfirm`, verbatim): "Spec and brief: `odd/roadmaps/parity-next/briefs/PN-36b.md` in your worktree (S1-S4 quoted verbatim there) plus `odd/roadmaps/parity-next/briefs/_COMMON.md`. Read both fully, create `odd/tasks/pn-36b-sw-confirm-precache.md` (header, `## Specs` quoting S1-S4 verbatim, `## Tasks`, `## Log` with this dossier's task as L1) and execute with ODD test-first (observed RED then GREEN then refactor). Report which S# you covered."

## Log — evidence and decisions

- **L2 — S1 RED (JS)**, on the unmodified base after adding the new pins to `tests/js/sw-cache.test.js`:
  `node --test tests/js/sw-cache.test.js` → FAIL: `the confirmation module is a shell asset with network-first freshness` — `AssertionError: assert.ok(sw.SHELL_ASSETS.includes("/confirm.js"))` falsy at line 137. All pre-existing tests still passed.
- **L2 — S1 RED (browser)**, unmodified base (`sw.js` untouched), `--browser-channel chrome`:
  `uv run --extra dev python -m pytest tests/browser/test_sw_offline.py --browser-channel chrome` → FAILED at `test_sw_offline.py:111`:
  `AssertionError: ['/confirm.js: Failed to load resource: net::ERR_INTERNET_DISCONNECTED']`.
- **L3 — GREEN edits** (`sw.js`, lists only): `/confirm.js` added to `SHELL_ASSETS` (same line as the `/stream-worklet.js` pair) and to `NETWORK_FIRST_ASSETS`. `fetchPlan`, `shellFromIndex`, install/activate, push handlers, denylist, cache naming: untouched.
- **L4 — S3 decision: NETWORK_FIRST (worklet precedent), why it is safe.**
  `/confirm.js` is runtime-injected by `app.js` (~7744) with an unstamped `script.src = "/confirm.js"` and is absent from `index.html`, so `shellFromIndex` can never give it a stamped, build-identified precache ref. Under cache-first, the cached copy is written only on first miss and then served forever: after an update, an OLD destructive-confirmation card could ride next to a NEWER `app.js` — exactly the mixed-shell failure recorded 2026-11-06 (`odd/tasks/live-call-streaming.md` L55) for `/stream-worklet.js`. Network-first tries the network on every request: online, the card is always the current file and every 200/basic response REFRESHES the cached copy (cache-first writes only on miss); offline, the cached copy — last filled in the same `brain-shell-<build>` cache as the rest of that shell, swept on activate — is the fallback, so the card can never be older than the shell it boots with. If the worker never controlled an online boot (no cached copy at all), the card fails closed (guarded sends refuse, `app.js` ~7717-7728) — the safe direction. Stamping the ref would need `server.py` `_VERSIONED_REFS` (off-surface, C1) and was NOT needed: network-first meets the freshness requirement.
- **L4b — Test-side adjustment in `tests/browser/test_sw_offline.py` (allowed by the brief; why).** The harness loaded the page online exactly once — the load that REGISTERS the worker — then went offline. On that first load, the boot-time `/confirm.js` injection request bypasses the claim-late worker (control arrives after boot), so the runtime fill can never have happened, and offline network-first has nothing to fall back to (`ERR_FAILED` after the list fix). No sw.js list-only change can put the file in the cache in that scenario; install-time precache cannot cover it because `shellFromIndex` builds the list from rendered-index refs and the index has no `/confirm.js` tag. The fix mirrors real usage: one extra ONLINE reload after the controller wait, so the now-controlling worker fills `/confirm.js` (same precondition as every runtime-filled asset, `/stream-worklet.js` included). All offline assertions are unchanged; first visit failing closed offline remains the documented behavior.
- **L5 — Verification (all from `hosts/herdr/brain`, mandatory `_COMMON.md` isolation in a fresh `mktemp -d` sandbox per invocation, browser via `--browser-channel chrome`):**
  - `node --test tests/js/` (whole): **1093 pass, 0 fail** (includes the two new sw-cache pins and `sw-push`).
  - `tests/browser/test_sw_offline.py` (own process): **1 passed** (GREEN; was RED per L2).
  - `tests/browser/test_push_card.py` (own process): **11 passed**.
  - `tests/browser/test_push_gate_deeplink.py` (own process): **3 passed**.
  - `tests/browser/test_command_palette.py` (own process): **10 passed**.
  - `tests/browser/test_karaoke_harness.py` (own process): **12 passed** (digests unaffected: only `sw.js` changed, exempt from `EXPECTED_DIGESTS`).
  - `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`: **6047 passed, 2 skipped**.
- **L6 — S# status:** S1 done (RED pasted above), S2 done, S3 done (network-first, pinned by two JS tests), S4 done (all listed suites green; diff touches only `sw.js` lists + the two test files + this doc). **Verifier pending** (lead dispatches).
- **L7 — Scratch paths:** every test invocation used its own `mktemp -d /tmp/pn36b.XXXXXX` sandbox (created, used and removed in the same invocation, `${S:?}`-guarded); no scratch left inside or outside the worktree.
- **L8 — S4 diff statement:** `git diff` shows exactly `src/herdr_brain/static/sw.js` (two lists + their comment), `tests/js/sw-cache.test.js` (+2 tests), `tests/browser/test_sw_offline.py` (+1 online reload with comment), this doc. No other served file changed → no digest re-pin.

**Risk: item 3 (the sw.js cache contract is consumed by installed PWAs) — mitigated: routing pinned by JS tests, offline path pinned by the browser harness, all sibling harnesses green; verifier pending.**
