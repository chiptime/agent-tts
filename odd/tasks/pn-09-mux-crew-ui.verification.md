# PN-09 — Independent read-only verification verdict (pn-mux-crew-v)
Date: 2026-12-15 · Verifier: fleet worker pn-mux-crew-v (independent, not the author)
Candidate: worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-09-mux-crew-ui`,
branch `feat/pn-09-mux-crew-ui`, base `main` @ afbe071, ALL UNCOMMITTED
(9 modified + 5 new files — matches the dossier). Diff surfaces: app.js, herd-sheet.js,
sw.js, index.html, i18n/{es,en}.js, tests (conftest.py, test_karaoke_harness.py,
push-deeplink-wiring.test.js) + new tests (test_pn09_mux_host_ui.py, 3 JS files,
task doc). Within the brief's allowed surfaces. odd/tasks doc NOT trusted, all
evidence re-executed.

## Re-executed test evidence (own runs, `_COMMON.md` isolation, scratch removed)
- `node --test tests/js/pn09-mux-ui.test.js tests/js/pn09-host-deeplink.test.js tests/js/pn09-host-toast.test.js`: 35 pass, 0 fail.
- `node --test tests/js/`: 1145 pass, 0 fail.
- `pytest tests/browser/test_pn09_mux_host_ui.py --browser-channel chrome -q`: 9 passed.
- `pytest tests/browser/test_crew_herd_pwa.py tests/browser/test_push_gate_deeplink.py tests/browser/test_conv_sheet_spaces_layout.py tests/browser/test_karaoke_harness.py tests/browser/test_pn22_differential.py --browser-channel chrome -q`: 36 passed (candidate).
- `pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q`: 6111 passed, 2 skipped (first attempt had 1 fail in test_hook_permissions — my too-long TMPDIR broke the AF_UNIX socket path; with a short scratch dir: green. Environmental, not the diff).
- Base differential: git archive afbe071 → scratch → same 5 browser files: 34 passed + 2 failed. Both failures are `test_pn22_differential` infrastructure tests that shell out to `git -C <scratch>` — they cannot run in a git-less archive copy (CalledProcessError exit 128). All comparable harness tests behave identically base ↔ candidate.
- EXPECTED_DIGESTS re-pinned: recomputed sha256 myself for `/`, `/app.js`, `/herd-sheet.js`, `/i18n/en.js`, `/i18n/es.js` — ALL 5 match the pins byte-for-byte.

## Attack probes (live browser, scratch copy in /tmp, removed after)
6/6 pass. Hostile `<img src=x onerror="window.__pwn=1">`:
- as mux child name → mux-child row AND cockpit chip suffix render it verbatim as TEXT (no img element, `window.__pwn` never set);
- as mux `name` → note title verbatim text, no injection;
- as herd-row `host` → `.cr-host` chip verbatim text, no injection;
- as forged `?h=` → honest "no está en tu crew" toast with verbatim text, NO POST to `/call/context`, URL consumed; probe with unknown-h + valid pane also never selects;
- malformed mux shapes (`"garbage-string"`, `supported:"not-an-array"`, `capabilities:null`, only-unknown keys, `mux:null`) → note hidden, unknown keys never painted; known-missing cells still explained. All rendering paths go through `textContent` (verified in source: headNode, chip, note, toast plain path; toast `html` mount passes text as text to mountFormatted).
Bonus observed (by design): bare pane id + no snapshot yet → chip has NO child suffix (never guesses) until a sheet-open fetch re-renders.

## Verdict per S#
- **S1 — MET.** Mux note rides the on-open discipline: browser test pins zero `/state` traffic at boot and exactly 1 read per sheet open (openConvSheet is reached only from picker click / rail expand — verified callers). Closed capability vocabulary; absent/malformed mux renders nothing; unknown keys never shown raw (JS + my probes).
- **S2 — MET.** Localized chip «sin conexión (tmux)» with own `.unreachable` classes (index.html); child named from pane-id prefix or snapshot's unreachable child, never guessed; `mux-child:` informational row; raw "unreachable" never painted (pinned + probed); crew-peer path differential green.
- **S3 — MET out-of-call, with a declared off-surface boundary.** Host rides the announcer's own showToast seam as plain text (`herd.host_prefix`), cleared around every dispatch; no-host events unchanged (JS pins + wiring verified). In-call playback toasts are rendered by call-engine.js (off-surface) and show NO host — see AS-4.
- **S4 — MET (boot path).** sw.js: `data.host` additive; click plan appends `&h=` (URL-encoded) ONLY when host present; no-host plan deepEqual-pinned byte-identical to base; gate taps unchanged. Boot: consumes `h`+`pane_id` in ONE replaceState, waits bounded (10s) for a REAL /herd answer, unknown/unreachable/unverified → honest localized toast and NOTHING sent (no publish POST — browser-pinned); known host selects via ordinary flow; tap only focuses/opens; no credential in worker or URL.
- **S5 — MET.** 16 new keys present in BOTH es and en (verified by direct require probe; the doc's "19" is a miscount — cosmetic). No new interactive controls (mux note + mux-child rows are listener-free text — headNode attaches no handlers; chip is the pre-existing pill): the 44px clause is vacuously satisfied, worker's claim confirmed. Digests re-pinned correctly (own sha256). No new boot fetch (browser-pinned); conftest additions are purely permissive-additive (a `/state` default route + `h` in the bare-index deep-link param set — old harnesses' traffic and navigations untouched).
- **S6 — MET.** Older-server tolerance browser-pinned (no mux → nothing; no host → unchanged plans); differential 34/34 comparable harness tests identical base ↔ candidate; `?pane_id=`/`?gate=` previous behavior pinned (browser + re-anchored JS pins with intent preserved); pairing guard and payload credential-freeness untouched (unit suite green).

## Blockers
None. (First suite failure was my own too-long scratch path; reproduced clean per _COMMON.md.)

## Advisories (non-blocking, with evidence)
- **AS-1 — S4 focus path has no host verification.** When the PWA is ALREADY open, `focusOrOpen` (sw.js:479) drops `plan.hostId` and posts `brain-open-pane {paneId}` only; the page handler (app.js:6606-6608) selects without any host check. This is byte-identical to base behavior (not a regression — the message path never had a host to check), and the herd-entry guard incidentally blocks unknown-host pane ids once /herd has answered; the residual window is the herd-not-yet-loaded race. S4-as-written governs the boot path, which is MET — but the "unknown host sends nothing" guarantee doesn't extend to the most common tap path. Suggest a follow-up milestone threading hostId through the message channel (needs sw.js + app.js).
- **AS-2 — `?gate=<id>&h=<x>` interaction.** `applyPaneDeepLink` cleans the whole query when `h` is present, so a hand-crafted URL combining gate+h loses the gate (SW never emits gate+h; realistic input none).
- **AS-3 — host-prefixed announcement toasts lose the dismissal group.** `showToast` groups on a leading `🔊 `/`🔇 `; with `[host] ` prepended, host-carrying announcement toasts become ungrouped (each phrase-toast independent). Local/no-host events unaffected.
- **AS-4 — S3 in-call boundary (declared by the author, confirmed).** In-call announcement toasts render in call-engine.js (announce.js `attemptPlay` → enqueueAudio → call-engine showToast at ~967/1119/1121 with `announce.toast`, no host). Off-surface per the brief. S3 is honestly covered for the out-of-call paths (muted, blocked, text-only, and the pre-existing `.cr-host` row chip); during an active call a relayed event's toast shows no machine label. Advisory: a small follow-up in call-engine.js (inject/apply the same prefix) would close it.
- **AS-5 — doc nit.** Task doc says "19 new keys"; the actual PN-09 key set is 16 (all present in es+en, verified).

## Scratch paths
All created and removed in the same invocations: `/tmp/pn09v-*` (test isolation), `/tmp/p9v-*` (isolation), `/tmp/pn09v-probe-*` (browser probe copy incl. probe file), `/tmp/pn09v-base-*` (afbe071 archive for differential). Nothing left; nothing written inside the worktree or the main checkout; PYTHONDONTWRITEBYTECODE used for probes.
