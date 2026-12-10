# PC-05 `deps-dev` — deterministic dev pins + av runtime floor

Objective: exact `==` pins for `pytest`, `pytest-playwright`, `coverage` at the
proven-green main-venv versions, and `av>=18.1.1` as a runtime floor in the
brain, both guarded fail-closed by `tests/test_dependency_pins.py`.
Branch: `chore/pc-05-deps-dev` (worktree `pc-05-deps-dev`). Delivery: single
work-unit commit on the feature branch (no push/PR — lead decides).
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest`
(separate processes per C4). Engine venv for e2e: `cd engine && uv sync --extra dev`.

## Specs

- **S1 (operator D3)**: dev extra declares exact pins `pytest==9.1.1`,
  `pytest-playwright==0.7.2`, `coverage==7.16.2`, `playwright==1.65.3`
  (unchanged). Versions are the proven-green main-venv set from
  `odd/roadmaps/parity-close/research/PC-01-e2e.md` (Q5 table: 32/32 full
  suite). So the running service venv already satisfies the pins. `uv.lock`
  is not committed; no lockfile is added.
- **S2 (operator D4)**: runtime `dependencies` declares `av>=18.1.1` with a
  comment stating why: `av==18.1.0` is yanked on PyPI (memory bug when
  decoding audio). Exact spec string `">=18.1.1"`.
- **S3**: RED-first: `EXPECTED_DEV_PINS` in `tests/test_dependency_pins.py`
  is updated to the new pins BEFORE pyproject.toml, and the test fails.
  Installed-version guards for every exact pin are added in the style of
  `test_installed_playwright_matches_pin` (parametrized over all exact pins,
  playwright included), plus a test that runtime dependencies declare
  `av>=18.1.1`. The completeness assertion (keys cover EVERY dev
  requirement) keeps working.
- **S4 (C4)**: verification, each suite in its own process from
  `hosts/herdr/brain/` via `uv run --extra dev python -m pytest`:
  `tests/test_dependency_pins.py`; full unit/API
  (`tests/ --ignore=tests/browser --ignore=tests/e2e`); browser
  `tests/browser` (detached with log + `wait-until`); the 4 PC-01 e2e tests
  (`tests/e2e/test_m4_fallback.py::test_fake_providers_e2e`,
  `::test_cancel_during_fallback_zero_further_attempts`,
  `::test_no_duplicate_submissions`,
  `tests/e2e/test_m3_pending.py::test_kill9_host_pending_recovers_uncertain_no_replay`);
  JS `node --test tests/js/`. Engine `.venv` provisioned in the worktree
  before e2e (PC-01: required).
- **S5**: live STT path proof under av 18.1.1: run the STT/decoding-related
  unit tests (brain `test_stt.py`, `test_stt_hub.py`, `test_stream_vad.py`,
  `test_turn_detector.py`; engine `test_stt_*`) and a direct
  `av`/`faster_whisper.audio.decode_audio` decode probe; record which ran.
  Note: brain tests fake the whisper loader by design, so the decode probe is
  the piece that exercises av directly.
- **S6**: this doc records verification evidence and the EXACT operator step
  for the service venv (off-hours, main checkout, NOT this worktree):
  pip-install ONLY `av==18.1.1` into the existing service venv
  (`uv pip install --python .venv/bin/python "av==18.1.1"`), restart the
  USER unit (`systemctl --user restart herdr-brain.service`), post-check
  via `systemctl --user is-active` + `/health`, with a documented rollback.
  NEVER `uv sync` / `uv run` in the main checkout (verifier evidence: on a
  copy of the service venv, `uv sync --extra dev` upgrades 33 runtime
  packages — huggingface-hub 1.33.0→2.6.0 major, openai, fastapi,
  starlette, ctranslate2, onnxruntime, uvicorn, pydantic, httpx,
  cryptography…, removes pyee, adds opentelemetry-api — untested on the
  live CUDA STT path). Close with `Risk: item 5 (dependencies)`.

Scope: ONLY `hosts/herdr/brain/pyproject.toml` (dev extra + runtime
dependencies), `hosts/herdr/brain/tests/test_dependency_pins.py`, and this
doc. `static/` is NOT in the zone (C2). No service restarts (C7).

## Tasks

- T1 (S3) RED: update `EXPECTED_DEV_PINS`, add installed-version guards +
  av runtime-floor test; observe failure. Route: inline.
  DONE — RED observed first: `4 failed, 2 passed`
  (`test_dev_extra_declares_expected_pins`, `...exact_pin[pytest]` 9.2.0≠9.1.1,
  `...exact_pin[coverage]`, `test_runtime_dependencies_declare_expected_floors`
  av None; playwright guards passed, env already 1.65.3).
- T2 (S1,S2) GREEN: edit `pyproject.toml`; `uv sync --extra dev` in the
  worktree; confirm `uv pip list` versions. Route: inline.
  DONE — sync diff `- coverage==7.18.0 + coverage==7.16.2`,
  `- pytest==9.2.0 + pytest==9.1.1`; `uv pip list`: av 18.1.1,
  coverage 7.16.2, faster-whisper 1.2.1, playwright 1.65.3, pytest 9.1.1,
  pytest-playwright 0.7.2. Pins test then `6 passed`.
- T3 (S4) Verification suites per C4. Route: inline (own-process commands).
  DONE — all separate processes, sequential, from `hosts/herdr/brain/`:
  - `pytest tests/test_dependency_pins.py`: **6 passed** (0.03s)
  - `pytest tests/ --ignore=tests/browser --ignore=tests/e2e`: **5327
    passed, 0 failed** (172.2s)
  - `node --test tests/js/`: **927 pass / 0 fail** (3.1s)
  - engine venv provisioned: `engine && uv sync --extra dev`; imports of
    edge_tts, miniaudio, agent_tts verified OK (PC-01 green config)
  - `pytest tests/browser`: **534 passed, 6 skipped** (21:53); harness
    runtime line confirms pytest 9.1.1 / pytest-playwright 0.7.2 ran
  - 4 PC-01 e2e tests (m4 ×3 + m3 kill9): **4 passed** (27.73s, low load)
- T4 (S5) STT/decoding proof + av decode probe. Route: inline.
  DONE — brain `test_stt.py test_stt_hub.py test_stream_vad.py
  test_turn_detector.py`: **127 passed**; engine `test_stt_transcriber.py
  test_stt_worker.py test_stt_capture.py test_stt_cli.py`: **181 passed**.
  Live decode probe (worktree venv): av 18.1.1 + faster_whisper 1.2.1
  import; `faster_whisper.audio.decode_audio` decoded a generated 16 kHz
  WAV via BytesIO → 16000 float32 samples. Note: brain/engine tests fake
  the whisper loader by design, so this probe is the piece exercising av's
  decode path directly (the 18.1.0 yank was a decoding memory bug).
- T5 (S6) Evidence + operator step recorded; commit. Route: inline.
  DONE — this section; commit on `chore/pc-05-deps-dev`.

## Operator step for the service venv (NOT executed here, C7)

**NEVER `uv sync` / `uv run` in the main checkout.** On a copy of the
service venv with this pyproject, `uv sync --extra dev` upgrades 33 runtime
packages (huggingface-hub 1.33.0→2.6.0 major, openai, fastapi, starlette,
ctranslate2, onnxruntime, uvicorn, pydantic, httpx, cryptography…),
removes pyee and adds opentelemetry-api; that set is untested on the live
CUDA STT path. `herdr-brain.service` is a USER unit: no sudo.

Run OFF-HOURS from the MAIN checkout `/home/bruno/Code/personal/agent-tts`:

```bash
# 1. Pre-check the currently installed av (expect 18.1.0):
cd /home/bruno/Code/personal/agent-tts/hosts/herdr/brain
uv pip show --python .venv/bin/python av | head -2

# 2. Upgrade ONLY av (touches nothing else):
uv pip install --python .venv/bin/python "av==18.1.1"

# 3. Restart (user unit — no sudo):
systemctl --user restart herdr-brain.service

# 4. Post-check (expect: active, and a 2xx from /health):
systemctl --user is-active herdr-brain.service
curl -fsS http://127.0.0.1:8741/health
```

Rollback (if anything looks wrong after step 4):

```bash
uv pip install --python .venv/bin/python "av==18.1.0"
systemctl --user restart herdr-brain.service
curl -fsS http://127.0.0.1:8741/health
```

Note: until this operator step runs, `test_installed_av_satisfies_declared_floor`
fails in the main service venv (av 18.1.0 there) — on purpose, fail-closed.
The dev pins were chosen as the main-venv set on purpose; nothing in the
dev extra needs touching in the service venv.

Risk: item 5 (dependencies)

## Log

- L1 (2026-12-10, fleet kickoff): "PC-05 deps-dev: exact pins (==) for
  pytest, pytest-playwright and coverage at versions proven green
  (lead's choice: main-venv set pytest==9.1.1, pytest-playwright==0.7.2,
  coverage==7.16.2; uv.lock stays unversioned); av>=18.1.1 as runtime floor
  in brain dependencies with comment (18.1.0 yanked). Upgrading the service
  venv + restarting herdr-brain.service is the operator's step, not ours."
  RED-first per brief; full C4 verification; STT live-path proof; evidence +
  operator step recorded here; close with Risk: item 5.
- L2 (2026-12-10, execution evidence): RED→GREEN order kept (tests updated
  and observed failing BEFORE pyproject edit). All C4 suites green, results
  under Tasks T1–T5. No `static/` change (C2 moot, EXPECTED_DIGESTS
  untouched). No uv.lock committed (none tracked; worktree-local only).
  Scratch: browser-suite log at `/tmp/opencode/pc05-browser.3Hv0/`
  (browser_suite.log); leave-in-place, do not delete (per governance).
- L3 (2026-12-10, verifier correction batch): independent verifier
  depsdev-v on 17d639e: S1-S5 MET, S6 UNMET, one blocker. Evidence: on a
  COPY of the main service venv with this pyproject, `uv sync --extra dev`
  upgrades 33 runtime packages (huggingface-hub 1.33.0→2.6.0 major,
  openai, fastapi, starlette, ctranslate2, onnxruntime, uvicorn, pydantic,
  httpx, cryptography…), removes pyee, adds opentelemetry-api; live CUDA
  STT untested on that set. Also `herdr-brain.service` is a USER unit (no
  sudo). Correction applied: operator step rewritten to pip-install-ONLY
  av==18.1.1 + `systemctl --user` (with rollback), explicit "never uv sync
  / uv run in the main checkout"; added durable probe
  `test_installed_av_satisfies_declared_floor` (declared `>=` floor vs
  installed av as int tuples, message names the yank + operator step);
  doc notes that this test fails in the main venv (av 18.1.0) until the
  operator step runs, on purpose. Recheck: test_dependency_pins.py →
  7 passed (observed, see T5).
