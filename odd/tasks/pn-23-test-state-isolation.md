# PN-23 — The test suite never writes the operator's real state (`daemon.pid`)

Objective: isolate every test that runs the server entrypoint from the operator's real state dir, add a repair-and-fail-loud guard, and document the isolation rule. Branch `fix/pn-23-test-state-isolation` @ worktree `/home/bruno/Code/personal/agent-tts-worktrees/pn-23-test-state-isolation`, based on `main` @ `ffacbe6`. Delivery: work-unit commits on the branch (one per spec, C6); no push, no merge. Test runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain/` with HOME/TMPDIR/HERDR_BRAIN_STATE_DIR/XDG_CONFIG_HOME/XDG_STATE_HOME exported to a short `mktemp -d` outside the worktree (rule of `briefs/_COMMON.md`).

## Specs (verbatim from `odd/roadmaps/parity-next/briefs/PN-23.md`)

- **S1 — The leaking test isolates its state.** `test_server_entrypoint_uses_resolved_persisted_port` points the state directory at a temporary directory, and asserts that the PID file was written under that directory. Running that test file alone with the operator's real `HOME` leaves `~/.local/state/herdr-brain/daemon.pid` byte-identical (prove it with a hash before and after).
- **S2 — Every unit/API test that runs the server entrypoint is isolated.** Audit the unit/API suite for tests that call `server.main()`, spawn `-m herdr_brain.server`, or start the app's uvicorn server in a subprocess; each one isolates `HERDR_BRAIN_STATE_DIR` (or `HOME`) so it cannot touch the real state directory. List every test you audited and what isolates it; fix the ones that leak.
- **S3 — A guard that repairs and fails loudly.** `tests/conftest.py` snapshots the real PID file (path, content, modification time) at session start when it exists, and at session end compares: if a test changed it, the guard restores the original content and makes the session fail with a message that names the guard and the suspected leak, so a future leak is both repaired and visible. The guard writes nothing when the file did not change, and never creates the file when it did not exist.
- **S4 — The documented commands are safe.** The test commands in `hosts/herdr/brain/README.md` (or the brain's docs, where the commands are documented) state that `HOME`, `TMPDIR`, `HERDR_BRAIN_STATE_DIR`, `XDG_CONFIG_HOME` and `XDG_STATE_HOME` must point at a temporary directory outside the workspace, and why. The root `AGENTS.md` is not edited by this milestone; say in your report that its test section should carry the same note.

## Tasks

| ID | Spec | Route | Status | Commit / evidence |
|----|------|-------|--------|-------------------|
| T1 | S1 | inline | done | RED→GREEN in `tests/test_resolve.py`; commit `e636102` |
| T2 | S2 | inline | done | audit table in `## Log` (L2); no leak found beyond T1; commit `376fd76` |
| T3 | S3 | inline | done | guard in `tests/conftest.py` + `tests/test_state_isolation_guard.py`; RED→GREEN; commit `04b74de` |
| T4 | S4 | inline | done | README "Tests and smoke" isolation note; commit `9fca4c4` |
| T5 | all | inline | done | verification commands + report; verifier pending |

## Log

- **L1** (operator approval, 2026-12-13 via fleet kickoff): "Hito **PN-23 (La suite de pruebas nunca escribe el estado real del operador (daemon.pid))** del roadmap odd/roadmaps/parity-next/ROADMAP.md (tipo bug). El operador aprobo el roadmap; los briefs SON el plan aprobado. Empieza ahora; no hace falta aprobar ningun plan en esta pestana." Worktree own task, briefs are the approved plan; no plan approval needed in this tab.
- **L2** (2026-12-13, S2 audit — every unit/API place that runs the server entrypoint):
  | Test / suite | Runs the entrypoint? | Isolation | Verdict |
  |---|---|---|---|
  | `tests/test_resolve.py::test_server_entrypoint_uses_resolved_persisted_port` (`tests/test_resolve.py:289`) | YES — `server.main()` in-process, `uvicorn.run` patched | only `XDG_CONFIG_HOME`; no state dir → pid file landed under real `$HOME/.local/state/herdr-brain/` (`config.py:508` resolves from `HERDR_BRAIN_STATE_DIR` else `~/.local/state/herdr-brain`; `server.py:6286-6291` writes it) | **LEAKS → fixed in T1** |
  | `tests/test_port_policy.py` (`-m herdr_brain.server` argv at :216/:261/:298) | NO — argv is recorded by a stub PROBE python (`Rig` installs `.venv/bin/python` as an echo stub, `test_port_policy.py:92`); real module never imported; launcher runs get hermetic `HOME`/`XDG_*` (`env()` :105-115) | Rig sandbox | no leak |
  | `tests/e2e/conftest.py::brain` (:235-279) | real `uvicorn.Server` in-thread, but `create_app` (never writes `daemon.pid`; only `main()` does) and Settings from `SETTINGS_KWARGS` → `state_dir="/tmp/herdr-brain-test-state"` (`tests/conftest.py:46`) | fixed /tmp state dir | no leak |
  | `tests/browser/conftest.py` | NO — "Isolated browser scope; never import the service" (:1); route-only doubles | n/a | no leak |
  | `tests/test_consult.py`, `tests/test_read_token_gate.py`, `tests/test_security_access_regressions.py` | NO — patched uvicorn/records/kwargs only | n/a | no leak |
  All other unit/API files import `create_app`/symbols; `create_app` has no pidfile write. E2e's engine subprocesses write engine state, never the brain pidfile.
- **L3** (2026-12-13, T1 evidence): RED observed faithfully against the ORIGINAL test (stashed edit, fake home `/tmp/pn23/s1/hashhome` holding sentinel pidfile `424242\n`, no `HERDR_BRAIN_STATE_DIR`): the original test PASSED while overwriting the simulated operator pidfile — sha256 `92fb72da…` → `abbc5d76…`, content `424242` → `1389852` (the pytest pid). Exactly the 2026-12-13 incident shape: green test, corrupted live state. GREEN after pinning `HERDR_BRAIN_STATE_DIR`: whole `tests/test_resolve.py` (35 tests) passed and the sentinel stayed byte-identical (`92fb72da…`, content `424242`).
- **L4** (2026-12-13, T3 evidence): guard RED (ImportError) → GREEN; pytester subprocess integration proves exit 1 + guard-named stderr on leak, restore of content+mtime, and inert behavior when the pidfile did not exist at session start (a service starting mid-run is legitimate — the guard must never damage live state).
- **L5** (2026-12-13, T5 verification): unit/API suite `uv run --extra dev python -m pytest tests/ --ignore=tests/browser --ignore=tests/e2e --ignore=tests/test_mux_tmux_live.py --ignore=tests/test_mux_zellij_live.py` with isolated env → 5368 passed, 0 failed (3 new tests vs `main` baseline 5365). JS: `node --test tests/js/` all green. Verifier: **pending** (lead dispatches per `_COMMON.md`; brief forbids spawning one myself).
- **L6** (2026-12-13, S4 report note): root `AGENTS.md` was NOT edited (out of scope per brief); its test section should carry the same isolation note as `hosts/herdr/brain/README.md` §"Tests and smoke".
