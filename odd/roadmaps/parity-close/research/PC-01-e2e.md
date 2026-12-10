# PC-01 — e2e-research: fresh-worktree e2e failures

Milestone PC-01 of `odd/roadmaps/parity-close/ROADMAP.md` (type: research).
Base `main` @ `9156502`, branch `research/pc-01-e2e`, worktree
`agent-tts-worktrees/pc-01-e2e-research`. Date: 2026-12-10, 10:56–11:52 CET.
Tracker task `c23d3725`.

## Verdict (one paragraph)

The four failing e2e tests are **not** caused by package versions or CPU
load. They fail deterministically in any checkout whose
`engine/.venv/bin/python` does not exist, because
`hosts/herdr/brain/tests/e2e/test_m4_fallback.py:92-95` then falls back to
`sys.executable` (the brain venv interpreter) for the engine subprocesses,
and that interpreter can neither import `edge_tts` (m4 tests: crash of the
double host before the first provider submit) nor bridge `agent_tts`
(m3 kill9: the pending tick exits rc=1 right after its claim). In the main
checkout `engine/.venv` exists (edge-tts 7.3.1, miniaudio 1.73, agent-tts
0.3.1 editable), so the same tests pass there. Recreating a worktree
`engine/.venv` (engine pins + `agent-tts` editable) turns all four tests
green (3/3 runs) and the full e2e suite back to **32/32 passed**, also
under synthetic CPU load.

## 1. Answers to the brief's questions

### Q1 — Does it reproduce in the fresh worktree env, machine as idle as observable?

**Yes, 100%.** The worktree had no `.venv` and no `uv.lock`; `uv sync
--extra dev` resolved Python 3.11.18 (same as main) with pytest 9.2.0.
Every run reproduced all four failures regardless of load (1-min load
average between 1.6 and 26 across runs).

### Q2 — Does it reproduce with the exact package set of the main venv?

**Yes, 3/3 runs.** The main venv freeze (57 pins: pytest 9.1.1,
pytest-playwright 0.7.2, coverage 7.16.2, playwright 1.65.3, fastapi
0.141.1, openai 3.19.2, starlette 1.7.0, uvicorn 0.54.0, pydantic 2.13.5,
huggingface-hub 1.33.0, minus the fresh-only `opentelemetry-api`) was
installed into the worktree `.venv` and verified byte-identical
(`uv pip list` diff empty). The failures persisted **unchanged in count,
identity and duration** — pytest 9.1.1 vs 9.2.0 and every other differing
package are therefore ruled out as causes.

### Q3 — Does it reproduce under controlled CPU load?

**Yes, 3/3 runs, identical shape.** Twenty busy-loop spinners (PIDs in the
scratch `load_pids.txt`) drove the 1-min load to ~19–23; the four tests
failed exactly as before (~126 s per run, same as unloaded). Load is ruled
out. A post-fix run **under the same synthetic load** (fresh pins + engine
venv) passed 4/4 in 28.2 s — the fix condition is load-robust too.

### Q4 — Root cause

Two distinct crash sites, one shared cause: the engine subprocess
interpreter lacks the engine's third-party dependencies.

**ENGINE_PY resolution — `tests/e2e/test_m4_fallback.py:92-95`**

```python
_ENGINE_VENV_PY = REPO_ROOT / "engine" / ".venv" / "bin" / "python"
ENGINE_PY = _ENGINE_VENV_PY if _ENGINE_VENV_PY.exists() else Path(sys.executable)
```

A fresh worktree has no `engine/.venv` (venvs are untracked and never
shared), so `ENGINE_PY` becomes the brain venv python.

**m4 tests (3 failures).** The double host (`:126`,
shebang `:349`) answers contract probes **without importing the engine**
(`:270-277`), so the capabilities handshake succeeds. On
`--render-text-segmented` it runs `_install_engine_seams()` (`:226-231`)
→ `import agent_tts.fallback` → `agent_tts/providers/__init__.py:9` →
`providers/edge.py:7` → `import edge_tts` →
`ModuleNotFoundError: No module named 'edge_tts'` (probed directly).
The host dies before any provider submit: `M4_SUBMIT_LOG` stays empty, so
- `wait_for_submits` (`:638-649`, 30 s budget, called `:800-808`) finds
  `[]` → "submit evidence never satisfied (primary 3 submits + secondary
  1 blocked submit): []" — the observed message;
- no audio is produced, so the 45 s `wait_for_function` (`:703-709`,
  `:891-897`) waiting for `window.__probe.events` `ended` entries of all
  groups times out — "Page.wait_for_function: Timeout 45000ms exceeded".

**m3 kill9 (`test_m3_pending.py::test_kill9_host_pending_recovers_uncertain_no_replay`).**
The tick subprocess (`:996-1002`, interpreter `ENGINE_PY`, env
`PYTHONPATH=host lib` only, `:961-968`) claims the record
(`pending_queue.py:1512-1546` commits `announcing`), then dispatches via
`pending_queue.py:219-220` → `tts_engine.py:67-87` →
`from agent_tts import …` → ImportError → `tts_engine.py:99-104` prints
`Error: Missing agent-tts or required dependencies (No module named
'agent_tts'). Run scripts/bootstrap.sh` and exits **rc=1**; the enqueue
failure path resets the claim (`pending_queue.py:1572-1589`), so the row
is back to `pending` and never observable as `announcing`. Reproduced
manually with stderr captured:

```
Error: Missing agent-tts or required dependencies (No module named 'agent_tts'). Run scripts/bootstrap.sh
ok=false dispatched=0 claimed=dd554687-… reset=pending error=enqueue raised: agent_tts unavailable: 1
```

The test's tight poll loops then trip `tick.poll() is None` at
`test_m3_pending.py:1014-1017` ("the tick exited before the claim could be
observed: rc=1") or `:1026` ("…before the enqueue landed") — which of the
two depends only on poll timing, matching the observed "one of two
assertions". Note `:949`'s guard (`assert ENGINE_PY.exists()`) passes even
in the broken case because the *fallback* path exists.

**Why main passes:** `/home/bruno/Code/personal/agent-tts/engine/.venv`
has edge-tts 7.3.1, miniaudio 1.73 and agent-tts 0.3.1 (editable), so
`ENGINE_PY` resolves to a fully provisioned interpreter.

### Q5 — Recommendation

**This is a test-environment defect, not a product defect.** The engine,
host bridge and brain code are correct; the harness silently assumes an
engine venv that fresh worktrees do not have.

Smallest effective change (for PC-02 `e2e-fix`), two complementary pieces:

1. **Bootstrap the environment (the real fix):** ensure `engine/.venv`
   exists and can import `agent_tts` before running e2e — the same
   provisioning CI gets by installing the engine into the active
   interpreter (see the comment at `test_m4_fallback.py:93-95`). A
   worktree bootstrap step (e.g. `uv sync` in `engine/` or a documented
   script) is enough; no product code changes.
2. **Fail loudly and fast (cheap guard):** in the e2e session fixtures,
   probe the engine import condition (`ENGINE_PY -c "import
   agent_tts.fallback"` plus the `tts_engine` bridge) and fail the session
   with an actionable message ("engine venv missing: run …") instead of
   45 s timeouts and a misleading `[]`. Extend the insufficient
   `assert ENGINE_PY.exists()` (`test_m3_pending.py:949`) similarly.

**Proven-green versions for decision D3 (PC-05 `deps-dev`)** — version
pins are *not* the fix; both candidate sets are green once the engine venv
exists:

| Set | pytest | pytest-playwright | coverage | playwright | Evidence |
| --- | ------ | ----------------- | -------- | ---------- | -------- |
| fresh resolution | 9.2.0 | 0.7.2 | 7.18.0 | 1.65.3 | E1-E3 4/4 passed ×3; E0 full suite **32/32** |
| main venv | 9.1.1 | 0.7.2 | 7.16.2 | 1.65.3 | D1-D3 3/4 ×3 + D2 kill9 ×3; main 32/32 at 00:28 |

Recommendation: keep the current dev-extra spec
(`pytest>=8.0`, `coverage>=7.6,<8`, `pytest-playwright>=0.5,<0.8`,
`playwright==1.65.3`); optionally consider pinning `av>=18.1.1` elsewhere
(installer warned `av==18.1.0` is yanked: memory-corruption advisory) —
low priority, not implicated in any failure.

## 2. Result matrix (commands run, observed)

Target command (worktree, from `hosts/herdr/brain/`):
`.venv/bin/python -m pytest <4 tests> -p no:cacheprovider`.

| Run | Brain pins | `engine/.venv` | Load (1m) | Result |
| --- | ---------- | -------------- | --------- | ------ |
| A0 full suite | fresh (pytest 9.2.0) | absent | 6.0–26 | **4 failed**, 28 passed (399.7 s) |
| A1 / A2 / A3 | fresh | absent | 5.1 / 13.7 / 13.6 | 4 failed (125.8 / 125.5 / 125.3 s) |
| B1 / B2 / B3 | main (pytest 9.1.1) | absent | 5.9 / 8.0 / 11.4 | 4 failed (125.1 / 127.3 / 125.3 s) |
| C1 / C2 / C3 | main + 20 spinners | absent | 5.1 / **19.1** / **23.1** | 4 failed (126.9 / 127.0 / 127.2 s) |
| D1 / D2 / D3 | main | engine pins, no agent-tts | 22.2 / 13.8 / 11.7 | 1 failed (kill9), 3 passed (27.5 s ×3) |
| D2-1/2/3 | main | engine pins + agent-tts editable | low | kill9 **passed** ×3 (0.30 s) |
| E1 / E2 / E3 | fresh | engine pins + agent-tts editable | 1.6 / 1.6 / 3.9 | **4 passed** ×3 (27.7 s) |
| E0 full suite | fresh | present | 1.5 | **32/32 passed** (294.4 s) |
| EL (load) | fresh | present | spinners active | **4 passed** (28.2 s) |

Timestamps per run in the scratch `*_load_*.txt` files (2026-12-10,
11:20–11:52 CET).

## 3. Facts vs hypotheses

Observed facts (command + output):

- `uv pip list --python <main brain venv>` — main set: pytest 9.1.1,
  coverage 7.16.2, pytest-playwright 0.7.2, playwright 1.65.3, no
  edge-tts, no miniaudio, no agent-tts.
- `uv pip list --python <main engine venv>` — edge-tts 7.3.1, miniaudio
  1.73, agent-tts 0.3.1 editable.
- Probe with worktree brain venv python + `sys.path(engine/src)`:
  `import agent_tts.fallback` → `ModuleNotFoundError: No module named
  'edge_tts'`; `from agent_tts.daemon import delegate_enqueue` →
  `ModuleNotFoundError: No module named 'miniaudio'`.
- Manual kill9 reproduction with worktree engine venv (no agent-tts
  installed): tick rc=1 with the stderr quoted in Q4; claim reset to
  `pending`.
- Full matrix in §2.

Hypotheses (flagged, not proven):

- The 2026-11-23 32/32 run in "fresh environments" most likely had an
  `engine/.venv` present (e.g. created by an earlier `uv sync` in
  `engine/` of that worktree); today's fresh worktrees deterministically
  lack it. Not directly verifiable from here.
- Whether the e2e time budgets (45 s / 30 s) are also load-marginal:
  no evidence of that — fixed-condition runs passed in 27.7–28.2 s under
  load, and E0 took 294 s total at load ~1.5, leaving wide margin.

## 4. Hygiene report

- Main checkout: only read-only operations (`uv pip list`); no `uv run`,
  `uv sync`, `pip`, or tests executed there; `herdr-brain.service`
  untouched.
- Synthetic load processes: 20 zsh busy-loop spinners launched 11:33 and
  11:51 CET; PIDs recorded in scratch `load_pids.txt` and
  `load_pids2.txt`; both sets killed and verified **0 alive** after runs
  C and EL.
- Scratch (kept, not deleted): `/tmp/opencode/pc01.IkadRk/` (runner
  scripts, per-run logs, pin lists, `repro_kill9.py`),
  `/tmp/opencode/pc01.tick.XXXX` and `/tmp/opencode/pc01.kill9.*`
  (repro HOME/socket dirs, exact names in the dir listing of
  `/tmp/opencode`).
- Worktree-local artifacts created for the fix condition (untracked,
  git-ignored): `hosts/herdr/brain/.venv`, `hosts/herdr/brain/uv.lock`,
  `engine/.venv`. Commit below is docs-only; untracked dotfiles
  `.research-*.txt` were removed after use.
- Full-suite runtimes: failing env 399.7 s vs fixed env 294.4 s.
