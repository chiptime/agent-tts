# P132-09a — pure `crew/census.py` (safe census projection for `GET /crew/status`)

Branch `feat/p132-09a-crew-census-core` (base `main` @ `6951df5f`) · delivery: single branch, parent merges · runner: `uv run --extra dev python -m pytest` from `hosts/herdr/brain/` under a `/tmp/p132-XXXXXX` PN-23 sandbox.
Edit surface: `crew/census.py`, `tests/test_crew_census.py`, this file. ZERO edits to `server.py`, `access.py`, `static/`, `crew_runtime.py`, `crew/roster.py`.

## Specs
- **S1 (Strict allowlist & negative security assertions):** Every peer row contains ONLY `{"name", "state", "sweep_age_s", "added_at", "pane_count"}`; serialized JSON NEVER contains `url`, `cert_sha256_pin`, `secret_hash`, `token`, or raw secret values even when input peer records carry them.
- **S2 (Corrupt roster fail-closed):** Corrupt/unreadable roster produces `role == "unknown"`, `peers == []`, all counts 0, and a masked honest `reason` without raising an exception and without modifying/resetting the roster file on disk.
- **S3 (Solo host):** Absent/unconfigured crew produces `role == "solo"`, `peers == []`, `counts == {"total": 0, "fresh": 0, "unreachable": 0, "pending": 0}`.
- **S4 (Fresh / unreachable / pending + server-side `sweep_age_s`):** With injectable `clock`, `fresh`, `unreachable`, and `pending` peers all appear explicitly (unreachable peers never vanish), `sweep_age_s` is computed server-side (`>= 0.0`, `None` when never swept), `counts` sums match `len(peers)`, and peers are deterministically sorted.
- **S5:** `tests/test_crew_census.py` passes (RED->GREEN observed) and `ruff check` is clean in a SHORT `/tmp/p132-XXXXXX` PN-23 `SANDBOX` (`trap 'rm -rf "${SANDBOX:?}"' EXIT`).

## Tasks
- [x] T1 (S1-S4) RED tests `tests/test_crew_census.py` — route: inline — RED observed: `ImportError: cannot import name 'census'` at collection
- [x] T2 (S1-S4) GREEN `crew/census.py` — route: inline — 29 passed
- [x] T3 (S5) ruff, full unit/API suite, refactor — route: inline — 6753 passed, 2 skipped; ruff clean on E,F,W,I,B (house `Optional[...]` style kept, as in `crew/roster.py`)

Commit: single work unit on `feat/p132-09a-crew-census-core` (see `git log`).

## API contract for P132-09b
`build_crew_census(state_dir, *, roster=None, herd=None, clock=None, host_name=None) -> dict`
- `herd` = `CrewGateway.cached_herd(local_herd)` output (`panes` host-tagged, `peers[{name,state,sweep_age_s}]`); `swept_at` (epoch) is also accepted and aged with `clock`.
- Never raises; absent file = solo; corrupt/unreadable/unknown role = `role: "unknown"` + fixed reason; the roster file is only read.
- Peer set comes from the roster (herd names outside the roster are ignored); unknown herd state degrades to `pending`; `pane_count` is non-zero only for `fresh` peers.

## Verification evidence
- `tests/test_crew_census.py`: 29 passed.
- Full unit/API suite (`tests/ --ignore=tests/browser --ignore=tests/e2e` + live mux files): 6753 passed, 2 skipped, 0 failed.
- Independent verifier: pending (lead to spawn).

## Log
- L1 (2026-12-19): operator approved `parity-132` and all 28 defaults (Q1–Q28); brief P132-09a is the approved plan.
- L2: brief said `reason` must be "masked honest"; implemented as a FIXED sentence (never the loader message, which embeds the roster path) additionally passed through `mask_text`.
- L3: `added_at` is exposed as ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) per Q23; roster stores epoch floats.
