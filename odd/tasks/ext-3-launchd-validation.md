# EXT-3 launchd validation and EXT-1/EXT-2/EXT-3 runbooks

Objective: prove on Linux everything about the launchd agent that does not need a Mac, and give the operator exact runbooks for the rest. Branch `docs/ext-validation-closeout`, base `d67748b5`. Runner: `python -m pytest tests/test_cutover.py` from `hosts/herdr/brain`, isolated state.

## Specs
- S1. "write the launchd plist template and its validator test; you cannot run macOS: validate statically and document what the operator must check on a Mac; the GLM key is referenced by env name only, never written". The template and its first tests already exist (PN-16); S1 adds the installer-to-process proof.
- S2. The installer warns when the env file has no `GLM_API_KEY`, as `deploy/install.sh` does, and never prints a value.
- S3. The installer refuses, before touching anything, values that would render a wrong or unparseable plist, and unknown template placeholders.
- S4. "operator runbooks for EXT-1/EXT-2 with exact steps and pass/fail criteria (no real devices, no pairing, no push to real phones)", plus the Mac checks of EXT-3.

## Tasks
- T1 (S1, S2, S3) installer and tests. Route: inline (small, understood). RED: 10 failed, 9 passed in `-k Launchd`; GREEN: 76 passed in `tests/test_cutover.py`. The S1 test passed from the start: it pins behavior that was unproven, not broken.
- T2 (S4) `hosts/herdr/brain/docs/external-validation.md` and README link. Route: inline.

## Log
- L1 (2027-01-01): task received from the closeout lead; the quoted fragments above are verbatim from its dossier.
- L2: before S3, `&` in a path was expanded by `sed` into the matched token, and `<` or `&` produced invalid XML, both with exit 0.
- L3: two product gaps found while writing the runbooks, reproduced in scratch probes, not fixed here (out of scope). (a) `POST /pane/stop` for `host-b:w1:p1` reaches the local `stop_pane` (`server.py:5344-5376`); `crew/service.py` has no stop route. (b) `sw.js` returns before `showNotification` when a window is visible and focused, so a `cleared` push does not replace the earlier notice.
- L4: `crew join` needs the peer's certificate as input but only generates one after a successful join; the runbook creates it first with the command of `crew/tls.py`.

- L5: independent verifier `verify2` on `2eb324d5`: S1-S3 MET, S4 UNMET with four runbook blockers: the crew listener never authenticates a real client (base bug, `scope["ssl_object"]` is not set by uvicorn), a `cd` that broke a later relative command, an incomplete undo on the lead, and a missing Activar step. Correction batch 1 fixes the four and the advisory on quoted-empty and CRLF-empty keys (RED 3 failed, GREEN 79 passed). The `crew remove lead` undo was run in a scratch state dir: `solo`. Recheck on `bdb37981`: 4 of 4 RESOLVED, no regression found; the merge with `test/ext-4-rollback-rehearsal` is clean and 107 focused tests pass on it.
- L6: advisories left as they are: a non-UTF-8 path or a literal `@PYTHON@` in the install path renders a broken plist; some paths that `sh` could run are refused; a CRLF env file leaves `\r` on a real key.

Risk: item 5 (installer).
