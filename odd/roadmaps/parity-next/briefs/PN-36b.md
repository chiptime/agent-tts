# PN-36b — Offline shell: `confirm.js` missing from the service worker precache

Branch `fix/pn-36b-sw-confirm-precache` · Worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-36b-sw-confirm` · Milestone doc `odd/tasks/pn-36b-sw-confirm-precache.md`

Lane S (`static/`, YOURS alone right now, C1; no `server.py`, no `tools.py`). Follow `odd/roadmaps/parity-next/briefs/_COMMON.md`. The lead now owns the coordination of `sw.js`; you edit it ONLY in your worktree (based on a clean `main`).

## Evidence (lead, 2026-12-15, from the code)
- `tests/browser/test_sw_offline.py` fails since the PN-06 merge (`48e7633`): offline reload ends with `ERR_INTERNET_DISCONNECTED` on `/confirm.js`. Verified on the base by two independent verifiers (same line 111, same error), and reproduced with the system Chrome (`--browser-channel chrome`; Playwright's cache was lost on 2026-12-14).
- `app.js` injects the confirmation module at boot with `script.src = "/confirm.js"` (app.js ~7744) — an UNSTAMPED URL (no `?v=`), not an `index.html` tag. `sw.js` `SHELL_ASSETS` does not list `/confirm.js`, so it is never precached and the offline shell cannot load the destructive-confirmation card.
- Known sibling lesson (2026-11-06, `odd/tasks/live-call-streaming.md` L55): helpers referenced WITHOUT `?v=` that `sw.js` caches cache-first under the bare URL can leave an OLD helper next to a NEW `app.js` (mixed shell) for as long as the old worker controls the page. `/stream-worklet.js` therefore sits in `NETWORK_FIRST_ASSETS`.

## Specs (acceptance; quote them verbatim in your milestone doc)
- **S1 — RED reproduced.** On the unmodified base, `tests/browser/test_sw_offline.py` fails offline on `/confirm.js` (paste the failing output, `--browser-channel chrome`), and a JS unit test in `tests/js/sw-cache.test.js` asserting `/confirm.js` is a shell asset fails.
- **S2 — `/confirm.js` joins the offline shell.** `/confirm.js` is added to `SHELL_ASSETS` so the offline shell loads it; after the fix `test_sw_offline.py` passes.
- **S3 — No stale confirmation module.** Decide, with a test that pins it, how the unstamped `/confirm.js` is kept fresh: a destructive-confirmation card must never be an older build than `app.js`. Preferred: add it to `NETWORK_FIRST_ASSETS` like `/stream-worklet.js` (network first, cached copy only as the offline fallback). Explain in the doc why that choice is safe. Stamping the reference would need `server.py` (`_VERSIONED_REFS`), which is NOT yours: if you believe stamping is the better design, report `question` to the lead instead of widening.
- **S4 — Nothing else moves.** The fetch plans of every other asset, the API denylist, the push/notification handlers and the cache naming are unchanged; the existing `sw-cache`, `sw-push` JS tests and the push/palette/karaoke browser harnesses stay green; no served file other than `sw.js` changes (so no digest re-pin: `sw.js` is exempt from `EXPECTED_DIGESTS`).

## Allowed edit surfaces
- `hosts/herdr/brain/src/herdr_brain/static/sw.js` (the shell list and the network-first list ONLY)
- `hosts/herdr/brain/tests/js/sw-cache.test.js`
- `hosts/herdr/brain/tests/browser/test_sw_offline.py` (only if the failure needs a test-side adjustment; say why)
- `odd/tasks/pn-36b-sw-confirm-precache.md`

## Verification (from `hosts/herdr/brain` of your worktree, with the `_COMMON.md` isolation)
- `uv sync --extra dev` once in that worktree. Browser runs use `--browser-channel chrome`; never install browsers.
- RED first, then GREEN: `node --test tests/js/` whole once; `tests/browser/test_sw_offline.py` in its own process; the push and palette browser harnesses (`test_push_card.py`, `test_push_gate_deeplink.py`, `test_command_palette.py`) and the karaoke digest harness in separate processes; unit/API suite once at the end (`_COMMON.md` command).
- One work-unit commit (fix + tests + doc), Conventional Commits, no AI attribution.
