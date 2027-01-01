# EXT-4 — isolated rollback rehearsal

Branch `test/ext-4-rollback-rehearsal` (base d67748b5). Runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest`. Delivery: work-unit commits only, no push/merge.

## Specs

- **S1** — "One command, `python tools/rehearse_rollback.py` (stdlib only, run from hosts/herdr/brain), rehearses the sequence end to end: coexistence (reference on 443, brain on 8443) -> cutover (brain on 443) -> rollback (reference on 443, brain on 8443). It uses the REAL ops_cli serve/unserve, a REAL isolated brain server process and the REAL `herdr-tts --web-url`. Only tailscale, herdr and the reference panel are fakes: a fake `tailscale` with a JSON state file that executes the exact commands the verbs print, a fake `herdr`, and a small HTTP server acting as the reference."
- **S2** — "It asserts each step from observed state and prints one `PASS|FAIL <step>: <evidence>` line per step, exit 0 only if all pass. At least: who owns 443 and 8443 after each phase; front-door.json content and 0600 mode; `/health` of the brain and its `/pane/<id>` 302 during cutover; after rollback the \"Open Web\" URL built from the persisted WEB_URL reaches the reference; the brain still answers after rollback; brain state files that existed before the rollback (include a synthetic push subscription store and device registry) are byte-identical after it."
- **S3** — "Negative steps: with 443 owned by the reference, `unserve --root --serve-status` refuses (non-zero, no off command printed); with an unreadable status it also refuses."
- **S4** — "Isolation is enforced, not assumed: everything lives under one `tempfile.mkdtemp` directory (HOME, TMPDIR, XDG_*, HERDR_BRAIN_STATE_DIR, plugin config), ports are ephemeral and bound to 127.0.0.1, child processes get an explicit minimal environment (no inherited credentials, no provider keys, PATH with the fakes first), processes are stopped and the sandbox removed in a `finally` that validates the path (non-empty, absolute, inside the temp root, not the real home). The script refuses to start if any resolved path falls inside the real home's live state (~/.local/state/herdr-brain, ~/.local/share/herdr-tts, ~/.config/herdr-tts). `--keep` keeps the sandbox and prints its path."
- **S5** — "tests/test_rollback_rehearsal.py runs the rehearsal as a subprocess (exit 0, all steps PASS, sandbox gone), proves the refusal of S4, and proves the assertions have teeth with at least one injected failure (for example the fake tailscale ignoring `off`), which must end FAIL and non-zero. It must be hermetic for CI: no real tailscale, no herdr, no network beyond loopback."
- **S6** — "hosts/herdr/brain/README.md, section \"Cutover tooling (S8)\": a short paragraph on the rehearsal command and what it does not prove (real tailscale, the real reference panel, a real phone)."

Rule: a product defect in ops_cli/front_door/herdr-tts is not fixed here; it is reported to the lead.

## Tasks

| ID | Spec | Route | Status | Commit |
|----|------|-------|--------|--------|
| T1 | S1-S5 | inline | done (RED→GREEN) | 2380acff |
| T2 | S6 | inline | done (docs only) | 7e7c7fc1 |

## Log

- L1 (dossier, approved scope): "EXT-4: isolated rollback rehearsal (implementation, ODD). Approved scope: proceed directly, no plan approval needed."
- L2: live-service baseline before any run: daemon.pid = 6823, mtime 2027-01-01 10:51:57.746322766 +0100; front-door.json absent.
- L3: RED: `pytest tests/test_rollback_rehearsal.py` before the script existed: 6 failed (`can't open file ... rehearse_rollback.py`). GREEN: 6 passed in 8.05s.
- L4: decision: the cutover step points `--web-url` at the brain's 8443 URL, so the rollback's `--web-url https://<host>` has a value to replace (otherwise that step would pass even if it wrote nothing). The Open Web link comes from a real `send_ntfy_push` with a fake curl.
- L5: decision: `front-door.json` is compared byte-for-byte before the final `serve --https=8443`, which rewrites it by design; its new content is asserted by `rollback-front-door`.
- L6: focused (`tests/test_rollback_rehearsal.py tests/test_cutover.py tests/test_front_door.py`): 80 passed in 8.75s.
- L7: unit/API (`uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py`, plus `-v -p no:cacheprovider`): 7790 passed, 2 skipped, 1 warning in 311.44s. A first attempt hit the 900s tool timeout with machine load average ~4400; cause not established, the rerun (load watchdog) was green with transient peaks ~145. JS: 1876 pass, 0 fail. Isolation: `HOME`, `TMPDIR`, `HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` under `/tmp/x4dJwlVK` (removed).
- L8: live service untouched: after all runs daemon.pid = 6823, mtime 2027-01-01 10:51:57.746322766 +0100; front-door.json still absent.
- L9: observation, not fixed (ops_cli): `serve --root --serve-status FILE`, with FILE showing only the pre-cutover `:8443` brain mapping, records `"root": true, "port": 443, "url": "https://<host>:8443"`. No code reads `url` (unserve compares `target`), so the rollback is unaffected.
- L10: verifier: pending (the lead runs it).
- L11: rehearsal output, `python3 tools/rehearse_rollback.py` (Python 3.14.9, exit 0):

```text
PASS coexistence-ownership: 443=reference 8443=brain
PASS coexistence-front-door: mode=0600 {"command": "tailscale serve --bg --https=8443 http://127.0.0.1:58203", "port": 8443, "root": false, "target": "http://127.0.0.1:58203", "target_port": 58203, "ts": "2027-01-01T20:35:50+00:00", "url": "", "version": 1}
PASS refuse-foreign-root: exit=1, no off command, error: the live mapping on port 443 points at http://127.0.0.1:33167 — not what `serve` recorded (http://127.0.0.1:58203); refusing to retire it
PASS refuse-unreadable-status: exit=1, no off command, error: could not read the recorded `tailscale serve status --json` — ownership cannot be proven re-run it yourself and pass the file via --serve-status FILE|-
PASS cutover-ownership: 443=brain 8443=brain
PASS cutover-front-door: mode=0600 {"command": "tailscale serve --bg http://127.0.0.1:58203", "port": 443, "root": true, "target": "http://127.0.0.1:58203", "target_port": 58203, "ts": "2027-01-01T20:35:50+00:00", "url": "https://rehearsal.tailnet-fake.ts.net:8443", "version": 1}
PASS cutover-health: https://rehearsal.tailnet-fake.ts.net:443/health -> 200 {"status":"ok","version":"0.1.0","stt":"loading","tts":"degraded"}
PASS cutover-pane-redirect: https://rehearsal.tailnet-fake.ts.net/pane/w1:p1 -> 302 Location: /?pane_id=w1%3Ap1
PASS cutover-open-web: https://rehearsal.tailnet-fake.ts.net:8443/pane/w1:p1 -> 302 Location: /?pane_id=w1%3Ap1
PASS rollback-unserve-root: ran `tailscale serve --https=443 off`: 443=nobody 8443=brain
PASS rollback-reference-root: 443=reference 8443=brain
PASS rollback-open-web: https://rehearsal.tailnet-fake.ts.net/pane/w1:p1 -> 200 reference-panel /pane/w1:p1
PASS rollback-brain-answers: https://rehearsal.tailnet-fake.ts.net:8443/health -> 200 {"status":"ok","version":"0.1.0","stt":"loading","tts":"degraded"}
PASS rollback-state-unchanged: 5 files (daemon.pid, front-door.json, paired-devices.json, push-subscriptions.json, vapid.json); changed: none (front-door.json compared before the final re-serve)
PASS rollback-ownership: 443=reference 8443=brain
PASS rollback-front-door: mode=0600 {"command": "tailscale serve --bg --https=8443 http://127.0.0.1:58203", "port": 8443, "root": false, "target": "http://127.0.0.1:58203", "target_port": 58203, "ts": "2027-01-01T20:35:51+00:00", "url": "", "version": 1}
PASSED: 0 step(s) failed
```

- L12: lead: the `url` quirk (L9) stays as is, out of scope, recorded in the roadmap. Lead asked for a read-only account of the first unit/API run and the load ~4400 (L13-L17). No suite was run for it. Sources: this session's record in `opencode.db`, `journalctl`, `ps` output taken then, and the code.
- L13: first run, observed. One tool call, 21:07:47 to 21:22:47 (the 900s timeout), 2026-2027 clock as the machine reports it (2027-01-01). In order: the two commits, focused tests (80 passed, 8.75s), then the suite; the rehearsal and cleanup after it never ran. Suite start is about 21:08:00 (inferred). Command, from `hosts/herdr/brain`: `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py -q -p no:cacheprovider 2>&1 | tail -15`. Environment: `HOME=/tmp/x4dJwlVK/h`, `TMPDIR=/tmp/x4dJwlVK/t`, `HERDR_BRAIN_STATE_DIR=.../s`, `XDG_CONFIG_HOME=.../c`, `XDG_STATE_HOME=.../st`, `UV_CACHE_DIR` = the real uv cache; everything else inherited from the agent pane, including the real `PATH` and `HERDR_SOCKET_PATH`, `HERDR_ENV`, `HERDR_BIN_PATH`, `HERDR_PANE_ID`, `HERDR_TAB_ID`, `HERDR_WORKSPACE_ID`. The isolation recipe does not unset those and neither `conftest.py` nor `hermetic_path.py` does; whether any test reached the real herdr socket is unknown.
- L14: code state, observed. `rehearse_rollback.py` (mtime 21:07:20) and its test (mtime 21:06:26) are the committed 2380acff; `git diff 2380acff HEAD` over `tools/` and `tests/` is empty. Nothing changed in code between the first run and the green rerun. The rerun differed in: `-v` instead of `-q`, `-o faulthandler_timeout=60`, output to a file, `setsid timeout 600`, a load watchdog (abort above 200), and a wiped sandbox at the same path.
- L15: while loaded, observed. Nothing during the run (the call was blocked), and the last test reached is unknown (output went to `tail` and was lost). I killed nothing by hand; the tool timeout ended the shell. First look at 21:22:50: load 4452 / 3550 / 1843 (1, 5, 15 min); no pytest, sandbox or rehearsal process by command line. At 21:22:52: 1189 processes, 154 `/usr/bin/zsh`, 75 `bash .../agent-tts/hosts/herdr/tts-plugin/bin/herdr-tts` (main checkout; the 4 I printed were about 10.5 h old, the rest unchecked). At 21:22:57: one running thread, none in D. At 21:27:02: load 66 / 1514 / 1401. `t/` held `herdr-brain-hermetic-*`, `pytest-of-bruno`, `sr-*`, `zellij-1000`, `tmp*`; the rerun script deleted it, so that evidence is gone (my mistake). Other work started at the same time: postgres gate containers (`gate-pg-*`, `cp-perf-hnswcheck`) from 21:08:09 to about 21:22, a `bun test`, llm-hub serving 2-5 chat requests a minute.
- L16: inference, not observation. The 1-minute load fell from 4452 to 66 in 252s, which is pure decay (4452·e^-4.2 ≈ 67): the runnable tasks, thousands of them, were gone by 21:22:50, about when the timeout ended my command. The 5 and 15 minute values fit several minutes of that. This points at my run's process tree more strongly than my first report said. It does not prove it: other sessions were active, and I have no per-process sample from inside the window. Which test or process did it is unknown. In the rerun, load peaked at 145 mid-run, and the process count rose by about 800 for about 20s (about 21:35:11-31) after the tests had finished and just after another session's k6 container started (21:35:05); the cause of that rise is unknown.
- L17: re-spawn with fakes first on PATH, from code reading. Rehearsal: it runs `herdr-tts --contract-version`, `--web-url`, and a sourced `send_ntfy_push`; none reaches `herdr-tts`'s self re-invocations (restart relaunch ~l.4614, supervisor loop ~l.4758, first-run `exec` ~l.8604; `--web-url` is outside the first-run cases and `HERDR_ONBOARDING_NO_FIRST_RUN` is set). The fakes call nothing back, and the script never starts pytest. The supervisor loop runs one child at a time after a backoff. Brain suite: `test_port_policy.py` runs `herdr-brain _daemon` and `_daemon-supervised` in a stub rig (20-30s timeouts); I did not audit the other tests for spawning, so I cannot rule it out there. Separate weakness in my script: the brain starts in its own session, so a SIGKILL of the rehearsal (the test's 180s timeout does that) would leave an orphan brain and sandbox; none exists now and it spawns no copies.
- L18: suggestion before anyone reruns the full suite: run it inside `systemd-run --user --scope -p TasksMax=4000`, with `-v` to a file and `env -u HERDR_SOCKET_PATH -u HERDR_ENV -u HERDR_BIN_PATH`, sampling `ps` while it runs.
