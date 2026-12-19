# P132-60a — Push Snooze/DND + Cache Watch persistent stores (pure webpush lane C)

Objective: build `webpush/snooze.py` (`SnoozeStore`) and `webpush/cache_watch.py` (`CacheWatchStore`) — pure, fail-closed persistent stores, atomic 0600 files, injectable clocks. ZERO edits to `server.py` or `static/` (routes + service hook are lane B / P132-60b).
Branch: `feat/p132-60a-push-stores` (base `main` @ `3efe44a1`) · Worktree: `/home/bruno/Code/personal/agent-tts-worktrees/p132-60a-push-stores`
Test runner: `cd hosts/herdr/brain && uv run --extra dev python -m pytest` with PN-23 SANDBOX isolation.

## Specs

S1 (brief verbatim): `SnoozeStore.set_until(now + 30m)` reports `is_muted() == True`, persists across a fresh `SnoozeStore` reload from disk (`0600` atomic write), auto-expires once clock passes `until`, and `None` / past timestamp resumes immediately.

S2 (brief verbatim): `CacheWatchStore.should_notify(pane_id, global_enabled=...)` enforces `global_enabled OR is_watched(pane_id)` (empty list + global False → False; pane in list + global False → True; removed pane → False).

S3 (brief verbatim): `CacheWatchStore` masks `label` via `secrets_mask.mask_text` before persisting, enforces `MAX_WATCHED`, and `prune_stale` removes unseen panes older than TTL while keeping active ones.

S4 (brief verbatim): Corrupt JSON on disk for either store fails cleanly (unmuted / empty list) without crashing; valid files have `0600` mode inside `0700` dir.

S5 (brief verbatim): All `test_push_snooze_watch.py` and existing `tests/test_webpush*.py` + full unit/API suites pass in isolated `SANDBOX`.

Allowed edit surface (brief): `hosts/herdr/brain/src/herdr_brain/webpush/snooze.py` (NEW), `hosts/herdr/brain/src/herdr_brain/webpush/cache_watch.py` (NEW), `hosts/herdr/brain/tests/test_push_snooze_watch.py` (NEW), `odd/tasks/p132-60a-push-stores.md`. Do NOT touch `server.py`, `static/`, `webpush/service.py`, `webpush/coordinator.py`, or `webpush/cachewarn.py`.

## Tasks

- T1 [S1] RED→GREEN: snooze test suite (muted/persist/expiry/resume) → `webpush/snooze.py`. Route: inline. Commit: `3e81e137` (34→14 snooze tests green; RED observed as ModuleNotFoundError before module existed)
- T2 [S2,S3] RED→GREEN: cache-watch test suite (gate, masking, bound, prune) → `webpush/cache_watch.py`. Route: inline. Commit: <sha>
- T3 [S4] corrupt-JSON fail-safe + file mode assertions in both stores. Route: inline. Commit: <sha> (covered by the two suites: `test_wrong_shape_*`, `test_file_is_0600_inside_0700_dir`, cache-watch corrupt/shape/bad-rows tests)
- T4 [S5] run existing `tests/test_webpush*.py` + full unit/API suite in SANDBOX. Route: inline. Commit: —

## Log

- L1: Operator approved `parity-132` and all 28 defaults on 2026-12-19 (`_COMMON.md`); executing P132-60a per milestone brief `P132-60a.md`, source spec `A132-07-auth-push.md` §C.3/§D U2+U5a, Collie oracles `bridge/snooze.ts` + `bridge/cache/watch.ts`.
- L1a: Worktree synced (`uv sync --extra dev`); base commit `3efe44a1` clean on `feat/p132-60a-push-stores`.
