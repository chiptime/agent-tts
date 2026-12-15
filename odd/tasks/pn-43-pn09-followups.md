# PN-43 — PN-09 follow-ups

Objective: close PN-09's five verification advisories — host on the focus path, host on
in-call toasts, gate+h deep link, toast dismissal grouping, doc nit — with the
strings/digests/traffic contract (S6) pinned.
Branch `feat/pn-43-pn09-followups` · Worktree
`/home/bruno/Code/personal/agent-tts-worktrees/pn-43-pn09-followups` (base `main` @ `ac77cc2`)
· Test runner: `node --test tests/js/` + `python -m pytest` (isolate HOME/TMPDIR per
`_COMMON.md`; browser files with `--browser-channel chrome`).
Delivery: work-unit slices (S1 alone / S2+S4 / S3 / S5) left COMMIT-READY but UNCOMMITTED
(work window open until 19:00 — the lead commits after close).

## Specs (verbatim from the brief)

- **S1 — The focus path honors the host.** When a push tap finds the PWA already open, `sw.js` `focusOrOpen` today posts `brain-open-pane {paneId}` and drops `plan.hostId`, and the page handler selects the pane without any host check. The message now carries `hostId` additively (omitted when the plan has none: the posted message is `deepEqual`-pinned identical to today for a payload without `host`), and the page handler applies the SAME host validation the boot path uses (`deepLinkHost`/`applyPaneDeepLink` from PN-09): an unknown or unreachable host shows the same honest localized message and selects/sends nothing. A tap only focuses; nothing is approved, rejected or sent by it. No credential enters the message.
- **S2 — In-call announcement toasts name the machine.** During an active call, a relayed announcement carrying `host` shows the compact host label on its toast exactly like the out-of-call toasts (reuse PN-09's seam and its `herd.host_prefix` string; do not invent a second formatting path). Events without `host` render byte-for-byte as today. `host` is untrusted text: `textContent` only. Never start, hang up or otherwise drive a live call in tests or probes (no `#call-btn` clicks; test the seam through the harness).
- **S3 — `?gate=<id>&h=<member>` keeps the gate.** `applyPaneDeepLink` must not drop a `gate` parameter when `h` is present: both are consumed once and cleaned from the URL, and the gate card still opens. The service worker never emits that combination; this protects hand-crafted links. Previous `?pane_id=` and `?gate=` behavior stays pinned unchanged.
- **S4 — Host-prefixed announcement toasts keep their dismissal group.** `showToast` groups dismissal on a leading speaker/muted marker; PN-09's `[host] ` prefix defeats it. Keep the grouping for host-carrying announcements without changing local/no-host toasts (differential pinned).
- **S5 — Doc nit.** `odd/tasks/pn-09-mux-crew-ui.md` says 19 new keys; the real PN-09 key set is 16. Correct it (docs only, in your worktree).
- **S6 — Strings, sizes, digests, nothing else moves.** Every new user-facing string exists in `es` and `en`; any new control is ≥44 px at 390×844; every served static file you edit gets its SHA-256 re-pinned in `tests/browser/test_karaoke_harness.py` (`sw.js` excepted); no new boot-time fetch; the existing herd-sheet, push, approval and deep-link harnesses stay green (differential against `main`).

## Tasks

| ID | Spec | Route | Status | Evidence |
|----|------|-------|--------|----------|
| T1 | S1 | inline | done | JS RED 7-fail→GREEN 8/8 (`tests/js/pn43-focus-host.test.js`); sw.js focusOrOpen hostId additive + exported; app.js shared `verifyHerdHost`; browser 6/6 (`tests/browser/test_pn43_followups.py`); differential pn09-deeplink+wiring+sw-push green |
| T2 | S3 | inline | done | `applyPaneDeepLink` consumes gate only when host present (no new replaceState — pn09 boot pin count stays 1); browser gate+h unknown/known/no-host + verifier's requested-gate regression probe; `?gate=`-alone re-pin; test_push_gate_deeplink green |
| T3 | S4 | inline | done | explicit dismissal group derived from the UNPREFIXED text (`announcerToastGroup`/`announceToastGroup`); fallback derivation byte-identical; JS RED 2-fail→GREEN; hostile-host probe structurally unreachable |
| T4 | S2 | inline | done | call-engine `announcementHostPrefix` (herd.host_prefix, empty without host) + explicit groups at the 3 announcement toast sites; karaoke popup untouched; JS RED 4-fail→GREEN; html+host impossible (closed relay schema — advisory) |
| T5 | S5 | inline | done | key count re-verified against base a7698fa (16 added keys, es=en identical sets); T5 row + S5 verdict corrected in pn-09 doc, L5 note appended |
| T6 | S6 | inline | done | final digests re-pinned (/app.js 07c15014…, /call-engine.js bd194646…; sw.js excepted) and harness-verified post-correction; no new strings/controls/fetches; full suites green (see Verification) |

## Verification (commands and observed results, 2026-12-15)

All runs used the `_COMMON.md` isolation rule (`HOME`, `TMPDIR`,
`HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` on a fresh
`mktemp -d /tmp/pn43-*`, removed in the same invocation; browser files
additionally `PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright`,
`--browser-channel chrome`, no browsers installed). `uv sync --extra dev`
was run ONCE in this worktree's `hosts/herdr/brain` (never the main
checkout).

RED→GREEN was observed per behavior unit before implementation:
- `node --test tests/js/pn43-focus-host.test.js` (S1): RED **7 fail / 1
  pass** → GREEN **8 pass / 0 fail** after sw.js + app.js.
- `node --test tests/js/pn43-toast-group.test.js` (S4): RED **2 fail /
  3 pass** → GREEN **5 pass / 0 fail** after the showToast change.
- `node --test tests/js/pn43-incall-host-toast.test.js` (S2): RED
  **4 fail / 2 pass** → GREEN **6 pass / 0 fail** after call-engine.js.
  (Mid-flight test-side fixes only — slice anchors; behavior unchanged.
  S3's RED is the first verifier round: its gate probe proved the gate
  was dropped — the fix and its regression probe are the GREEN.)

Full battery (all observed green, AFTER the verifier correction batch):
- `node --test tests/js/`: **1165 pass, 0 fail** (PN-09 baseline 1145 →
  +20 net new tests).
- `uv run --extra dev python -m pytest tests/ --ignore=tests/browser
  --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py
  --ignore=tests/test_mux_zellij_live.py -q`: **6111 passed, 2 skipped,
  1 warning** in 175.16s — identical counts to the PN-09 baseline.
- `pytest tests/browser/test_pn43_followups.py tests/browser/
  test_push_gate_deeplink.py tests/browser/test_pn09_mux_host_ui.py
  --browser-channel chrome -q`: **19 passed** (7 new — incl. the
  verifier's requested-gate regression probe — + 12 differential).
- `pytest tests/browser/test_karaoke_harness.py
  tests/browser/test_pn22_differential.py
  tests/browser/test_crew_herd_pwa.py
  tests/browser/test_conv_sheet_spaces_layout.py --browser-channel
  chrome -q`: **33 passed** (digests byte-verified against the final
  re-pinned SHA-256s).
- Differential pins for unchanged behavior: no-host focus message
  deepEqual-identical (JS real drive), gate-alone cold start (browser),
  plain `?pane_id=` boot (browser, pn09 file), no-host announcement
  toasts byte-for-byte (explicit-group path yields the same " label"
  group; fallback derivation untouched for other call sites), PN-22
  module contracts.

## Verdict per S#

- **S1 — done.** sw.js: `notificationclick` forwards `plan.hostId`;
  `focusOrOpen` posts the message additively (`hostId` key present only
  when the plan has one — deepEqual-pinned byte-identical without host,
  real-driven in node against a stubbed clients registry); gate and
  openWindow paths pinned unchanged; `focusOrOpen` exported (additive).
  app.js: the boot's bounded verdict is extracted ONCE into
  `verifyHerdHost(host, onKnown)` used by BOTH `applyPaneDeepLink` and
  the `brain-open-pane` handler; unknown/unreachable/unverified hosts
  get the same honest localized toasts and NOTHING is selected or
  published (browser-proven: no POST /call/context); a known host
  selects through the ordinary flow; a message without hostId applies
  byte-for-byte as before; the tap only focuses; no credential in the
  message (`hostId` is a peer name). Verifier round 1: PARTIAL only for
  un-executed probes — the worker-half deepEqual drive and the browser
  no-publish coverage it named both exist and pass.
- **S2 — done.** call-engine.js `announcementHostPrefix(ann)` composes
  `herd.host_prefix` as plain text (empty string without host — the
  byte-for-byte branch) and the three announcement toast sites
  (teleprompter first window, single-window html, timeupdate advance)
  prepend it; the karaoke popup site stays un-prefixed (not an
  announcement); `textContent` only (no innerHTML on any touched path);
  no live call was started or driven anywhere (JS shape pins + existing
  browser suites). **Advisory (verifier round 1, reclassified with
  evidence):** a formatted (html) announcement could not show the
  text-borne host label — but `RELAY_FIELDS` (crew_runtime.py:131) is a
  CLOSED key set that refuses `html`, and the lead re-publishes relayed
  events via named fields only (server.py transition, `host=host`), so
  no realistic host-carrying announcement ever carries html; the same
  text+html structure pre-exists at baseline in the out-of-call path.
  Out-of-domain input, not a candidate defect.
- **S3 — done (after verifier round 1).** `applyPaneDeepLink` consumes
  `gate` ONLY when `h` is present (read before the ONE existing
  replaceState — no second cleanup, the pn09 boot pin count stays
  exact) and hands it to the existing `openGateDeepLink`; the browser
  proves gate+h keeps the card (unknown host → honest toast + card,
  known host → card, no pane_id → no selection) with the URL cleaned
  once; the verifier's regression probe pins that the REQUESTED gate id
  is resolved (a different live gate on the session → the honest
  "ya no está activa" for the requested gate + the host verdict, never
  a wrong card); `?gate=`-alone and plain `?pane_id=` re-pinned
  unchanged; the SW still never emits gate+h.
- **S4 — done (after verifier round 1).** The dismissal group is passed
  EXPLICITLY to showToast, derived from the UNPREFIXED announcement
  text (`announcerToastGroup` in app.js, `announceToastGroup` in
  call-engine — the same marker→label rule, `slice(2, colon)`), so the
  untrusted host label can NEVER pollute or defeat the grouping no
  matter what characters it carries (the verifier's bracket-host probe
  input is structurally unreachable); the fallback derivation for every
  other call site is byte-for-byte the pre-PN-43 rule; the rendered
  text is never cut; toast.js was not edited (off-surface).
- **S5 — done.** The real key set was re-verified by this worker against
  base `a7698fa` (16 added keys in es, 16 in en, identical sets — not
  trusted from the verdict alone); both "19" mentions in
  `odd/tasks/pn-09-mux-crew-ui.md` corrected to 16 with an L5 note.
- **S6 — done.** No new user-facing strings (reused `herd.host_prefix`,
  `announce.toast`, `push.host_*` — pinned present in es+en by the new
  suites); no new controls (44px clause vacuously satisfied — no new
  interactive element); digests re-pinned for exactly the edited served
  files (`/app.js` = 07c15014…53619bbc, `/call-engine.js` =
  bd194646…b36ae116d; `sw.js` excepted) and byte-verified by the harness
  AFTER the correction batch; no new boot-time fetch (the browser suites
  fail closed on undeclared traffic and all passed; the message path
  waits on the existing /herd polling, the gate consumption reuses the
  existing on-link /approval/current read); existing herd-sheet, push,
  approval and deep-link harnesses green (differential numbers above).

## Gaps / pending

- **Verifier**: round 1 (fresh read-only gentle-ai-verify) returned
  NOT READY with three blockers; the correction batch fixed S3 (real
  miss — the gate consumption had not been written) and S4 (explicit
  group), and reclassified the S2 html+host blocker as an advisory with
  schema evidence (closed relay key set). The bounded RECHECK returned
  **RESOLVED 3/3 with no new blockers** (see L5). **No open blockers;
  no pending proof.**
- Everything is COMMIT-READY but **UNCOMMITTED** (work window open until
  19:00; contract C8/C6). Suggested slices for the lead, honoring C6:
  (1) S1 ALONE (sw.js message channel — the high-risk unit: sw.js +
  app.js focus/verifyHerdHost hunks + tests/js/pn43-focus-host.test.js
  + test_pn43_followups.py + digest re-pin), (2) S2+S4+S3 (call-engine +
  app.js showToast/applyPaneDeepLink-gate hunks + pn43-incall-host-
  toast.test.js + pn43-toast-group.test.js + digest re-pin — the digest
  pins span slices; commit S1 first), (3) S5 docs only. If the lead
  prefers strict per-spec slices, the S3 hunks in app.js + the browser
  file's gate tests are separable from S1's.
- `tests/browser/test_sw_offline.py` NOT run (not a touched harness;
  same note as PN-09: may fail on the base for the Playwright-cache
  reason). e2e NOT run (not required by the brief). No build/typecheck
  beyond the suites (none required by the brief).
- Scratch paths: all `mktemp -d /tmp/pn43-*` created and removed in the
  same invocations; the verifier's round-1 scratch (`/tmp/pn43v-pVPh`,
  four `/tmp/at11-clean-install.*` it reported) and the recheck's
  `/tmp/pn43r-qwLO` removed by this worker. Nothing left inside the
  worktree or the main checkout.

## Log

- **L1** (2026-12-15, dossier): Fleet worker `pn-followups` on `parity-next-r6`. Hito PN-43
  (seguimientos de PN-09), tipo feature, alcance pequeño. Branch `feat/pn-43-pn09-followups`,
  worktree `.../pn-43-pn09-followups`, base `main` @ `ac77cc2`. El operador aceptó ("dale") el
  2026-12-15; los defaults del brief SON el plan aprobado. Contratos: C1 un solo worker en
  `static/` (server.py, tools.py, crew/**, webpush/** NO son míos); C4 fail-closed y
  enmascarado; C5 payloads aditivos; C6 el commit de S1 va solo; C7 ODD obligatorio; C8 sin
  push, sin reinicio del servicio, sin merge. Ventana laboral activa (mar ~17:4x): NADA se
  commitea hasta las 19:00 — dejar commit-ready y decirlo en el reporte. Verificador
  independiente obligatorio; si no puedo lanzar uno fresco de solo lectura, reportar
  "verifier pending". Nunca iniciar una llamada en vivo ni pulsar #call-btn. PN-22 split:
  buscar por símbolo; el bloque duplicado de `cockpit.js:66-71` NO es mío.
- **L2** (2026-12-15, mapping): The five advisories of
  `pn-09-mux-crew-ui.verification.md` map 1:1 to the specs: AS-1→S1 (sw.js:479 drops
  `plan.hostId`; focusOrOpen sw.js:488 posts `{type, paneId}`; page handler app.js:6604-6609
  selects without host check), AS-2→S3 (`applyPaneDeepLink` app.js:399-432 cleans the whole
  query when `h` is present and runs BEFORE the boot's `deepLinkGate()` read at app.js:6231,
  so gate+h loses the gate), AS-3→S4 (`showToast` app.js:3926-3937 groups only when the text
  STARTS with the 🔊 marker; the PN-09 prefix `[host] 🔊 …` defeats it), AS-4→S2 (in-call
  announcement toasts render in call-engine.js:1119/1121/1357 via `item.announcement` — the
  karaoke popup at 967 is NOT an announcement toast and has no host), AS-5→S5.
- **L3** (2026-12-15, in-scope design decisions, recorded per dossier §3):
  (a) S1 page half: the boot's bounded host verdict (herdKnown wait + `hostState` + the three
  honest toasts) is extracted ONCE into a shared `verifyHerdHost(host, onKnown)` helper used
  by BOTH `applyPaneDeepLink` (boot) and the `brain-open-pane` message handler (focus path) —
  the SAME validation, no second implementation. The no-host message branch stays
  byte-for-byte as today (`!lastHerdGet().length || herdEntry(target)` guard, unconditional
  select). The host branch applies the boot's own select guard (`target !== selectedPane`).
  (b) S1 worker half: `focusOrOpen` gains a 4th `hostId` parameter and posts it additively;
  the message for a payload without host stays `deepEqual`-identical (no hostId key);
  `focusOrOpen` is exported for node tests (additive export).
  (c) S3: the gate is consumed INSIDE `applyPaneDeepLink` only when `host` is present (the
  h+gate combination) — read before the URL cleanup, handed to the existing
  `openGateDeepLink`. Gate opening is NOT gated by the host verdict: `?gate=` alone never had
  host validation and `openGateDeepLink` is honest by itself (recoverGate arms only on the
  live gate). The `?gate=`+`?pane_id=` (no h) behavior is untouched — today the gate is
  dropped there, and S3 pins previous behavior unchanged.
  (d) S4: the group computation tolerates ONE optional leading `[...] ` label before the 🔊
  marker and slices the group from the marker exactly as the plain path does — the dismissal
  group remains the announcement label (the documented intent), byte-identical for no-host
  toasts. `toast.js` is NOT in the allowed surfaces, so the change is app.js-only.
  (e) S2: a `herd.host_prefix`-composed label (plain text) prepends at the three
  `item.announcement` toast sites in call-engine.js; announcements without host render
  byte-for-byte as today. The karaoke popup site (967) is NOT an announcement toast and is
  untouched. No new strings needed anywhere (S6 strings clause is satisfied by the reused
  keys, pinned in both locales).
- **L4** (2026-12-15, verifier round 1 + correction batch): the independent read-only
  verifier (gentle-ai-verify, fresh session, scratch copy under /tmp) returned NOT READY
  with three blockers. Disposition, each verified against evidence before acting:
  (1) S3 NOT MET — CORRECT and accepted: the gate consumption was planned (L3c) but never
  written; the gate+h browser tests had passed through ordinary boot recovery of the
  session's own live gate. Fixed: gate consumed inside `applyPaneDeepLink` when `h` is
  present + the verifier's requested-gate regression probe added (a DIFFERENT live gate on
  the session proves the requested id is resolved honestly).
  (2) S4 NOT MET — accepted in substance (parsing composed text is fragile for hostile
  hosts): replaced the regex-strip approach with an EXPLICIT group argument derived from
  the UNPREFIXED announcement text at every announcement composition site; the text
  derivation stays as the byte-identical fallback for all other call sites.
  (3) S2 NOT MET (formatted toast loses the text-borne label) — REJECTED as a blocker with
  evidence, recorded as an advisory: `RELAY_FIELDS` (crew_runtime.py:131) is a closed key
  set that refuses `html`, and the lead re-publishes relayed events via named fields only
  (server.py:6060 transition, `host=host`); no realistic host-carrying announcement can
  carry html, and the same text+html structure pre-exists at baseline out-of-call. No code
  change. Verifier's scratch removed by this worker (its 5 reported paths).
  Post-correction recheck (this worker): focused JS 132/132, browser pn43+gate+pn09 19/19,
  full JS 1165/1165, unit/API 6111+2skipped, browser karaoke+pn22+crew+spaces 33/33.
- **L5** (2026-12-15, verifier recheck — bounded, blockers only): RESOLVED 3/3. S3
  RESOLVED (browser file 7/7 incl. the different-live-gate regression probe; the deep-link
  JS set 31/31 incl. the one-replaceState boot pin). S4 RESOLVED (78/78 across the toast/
  announce suites; the fallback still yields " label" with the leading space; host
  characters cannot enter the group calculation). S2 RECLASSIFIED-ACCEPTED (the verifier
  confirmed independently: relay inbox rejects unknown keys and constructs the published
  announcement without html; the lead's transition passes named fields only). No new
  blockers in the correction hunks; worktree status identical before/after. The recheck's
  proposed durable probe was adopted and EXTENDED: "hostile prefixes cannot change the
  actual announcement group" executes the REAL announcerToastGroup via node:vm against
  three hostile host labels (focused set now 133/133; app.js bytes unchanged — digests
  stay valid). Recheck scratch /tmp/pn43r-qwLO removed by this worker.
