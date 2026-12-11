# Mux guards — fail-closed safety in the multiplexer port

Maintainer-facing summary of the two PN-04 guards (operator decisions D3
and D15 of 2026-12-11). Both follow the same principle: when the brain
cannot prove an operation is safe, it refuses honestly instead of
guessing — every refusal names the cause and what to do.

## tmux write guard (tmux older than 3.7, or unknown version)

**What it does.** Every WRITE operation of the tmux adapter
(`send_keys`, `send_recipe_keys`, `pane_run`, `send_prompt`, `send_text`,
`create_tab`) refuses with a `MuxRefusal` of reason `refused` when the
tmux server is older than 3.7, or when its version cannot be determined.
Reads (list/capture/probe) never gate.

**Why.** On tmux < 3.7, `window-size manual` plus window creation can
SEGFAULT the whole tmux server (upstream tmux
[#4849](https://github.com/tmux/tmux/issues/4849)) — the tab surface is
one `new-window` away from killing every pane on that server. The
version is already in hand: `probe()` parses `tmux -V`, the adapter
caches it, and the first write resolves it lazily when no probe ran
(one `tmux -V` per adapter, never a second shell-out per request).

**What the refusal says.** `mux refused (<capability>): tmux <version>
is older than the supported 3.7 minimum: writes are refused fail-closed
because tmux older than 3.7 can SEGFAULT its server on window creation
(upstream tmux #4849); upgrade tmux to 3.7 or newer`. When `tmux -V`
answers nothing usable, the same refusal names the undetermined version
and the same remedy. The reason is `refused` — the brain refuses for
safety — never `unsupported` (tmux can do it; this binary is unsafe).

**Behavior on tmux ≥ 3.7.** Byte-identical to before the guard: the
recorded CLI sequences in `tests/test_mux_tmux.py` are unchanged (the
test fixtures pre-seed the 3.8 cache).

## Pi steer demotion (honest refusal until re-accredited)

**What it does.** `pi` is out of `STEER_HARNESSES`
(`src/herdr_brain/send_receipts.py`): a steer request on a pi pane
answers the canonical honest steer refusal — the tools layer returns
`unsupported_steer` (mapped to HTTP 422) with a detail that names the
cause and the alternative: "a running turn of a pi agent cannot be
steered; send a normal reply instead". `/herd` no longer announces
`can_steer: true` for pi panes. Every other harness keeps exactly its
previous membership, and pi's INTERRUPT recipe (`esc`) is untouched —
the stop route still works.

**Why.** The 2026-11-19 live probe (queued mid-turn message, answered
at turn end) could not be re-verified (parity-close
`PC-06c-t4-live.md`): the recipe may be wrong, and `/herd` advertising
a steer the brain cannot reason about is the exact mistake the
capability tables exist to prevent.

**How to re-accredit.** Re-run a live pi probe on a throwaway session:
send text + Enter on a WORKING turn, observe the queued steering
message and its answer at turn end, then pin the evidence in the steer
table tests (`tests/test_send_receipts.py`) and re-add `pi` to
`STEER_HARNESSES`.
