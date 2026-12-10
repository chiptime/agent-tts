## PC-04b `call-audit` (new milestone, same worker, HIGH RISK items 2 and 3)

Operator decisions accepted 2026-12-10 («Dale!»):
- **D7:** `POST /call/start` and `POST /call/end` are recorded in `audit.log` (handler-side, like every other audited write).
- **D8:** `POST /calls/{call_id}/resume` (`server.py:2450`) is classified as a write: it reopens a previous call and makes it the active call, so it mutates state like start/end.

Setup:
- In your worktree, after PC-04's probe commit, create branch `fix/pc-04b-call-audit` from the tip of `fix/pc-04-call-routes` (`git switch -c fix/pc-04b-call-audit`). Keep `fix/pc-04-call-routes` untouched from then on.
- Zone (`owns`): `hosts/herdr/brain/src/herdr_brain/access.py` (only `_WRITE_RULES`/`classify` and comments), `hosts/herdr/brain/src/herdr_brain/server.py` (ONLY the handlers of `/call/start`, `/call/end`, `/calls/{call_id}/resume`), access/security/call tests under `hosts/herdr/brain/tests/` (including `tests/browser/test_call_session_browser.py`), and a new ODD doc `odd/tasks/pc-04b-call-audit.md`. `static/` remains forbidden: if the PWA's resume path breaks under the write rules, stop and report a `question`.

Flow (ODD, the brief is your plan):
1. Reuse the existing audit helper exactly as other write handlers do (find how e.g. `/pane/reply` or `DELETE /sent` record `audit_log.record(...)` with `audit_device(request)`); same line shape, an action name per route (propose `call_start`, `call_end`, `call_resume` unless an existing naming convention says otherwise). Record failures the way sibling handlers do (or not), consistently; never log secrets (C1).
2. RED first, one test per rule through the public HTTP interface: each of the three routes leaves exactly one audit line with the right action and device on success; refusals behave as siblings do; `classify("POST", "/calls/<id>/resume") == "write"`, with pairing enforced an unpaired caller is refused and a paired one succeeds; `/call/context` and `GET /calls/{id}` stay reads. Browser: the PWA resume flow still works with pairing enforced (it uses `readFetch`, same bearer).
3. Checks (C4): focused tests, full unit/API once, `tests/browser/test_call_session_browser.py`, `tests/browser/test_karaoke_harness.py`.
4. Differential check of `classify` vs `fix/pc-04-call-routes` tip: only `/calls/{id}/resume` changes.
5. Close with a `Risk:` line, commit (Conventional Commits), report `done` with SHA(s) and observed results.
