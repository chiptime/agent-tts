#!/usr/bin/env bash
# S1 harness — stop_audio must keep the engine's control channels reachable.
#
# Protocol (parsed by the checkers):
#   CASE <name> START
#   CASE <name> OK | CASE <name> FAIL
#
# A case is a function named case__<name> (hyphens become underscores).
# Run all cases:      bash tests/stop_cases.sh
# Run a subset:       CASES="name1 name2" bash tests/stop_cases.sh
# Exit status is non-zero iff any executed case failed.
#
# Rule under test (S1): a user stop must reach the ACTUAL player. The plugin
# delivers the stop through the engine's IPC sockets (both the herdr channel
# and the standalone default channel), so those socket files must survive a
# stop: unlinking a live daemon's socket orphans it (its bound fd keeps
# accepting, but no client can connect anymore), the next stop is a silent
# no-op while audio keeps playing, and the next playback spawns a second
# implicit daemon on the freed path — two listeners, the orphan unreachable.
#
# Hermeticity: the behavioral case plants live listeners at the literal
# /tmp/agent-tts-* engine-default paths, so the whole harness re-execs into
# an unprivileged user+mount namespace with a private tmpfs /tmp whenever
# possible (the NS_CANARY file proves the mount happened; without it the
# namespace flag alone is NOT trusted). Without a namespace the behavioral
# case fails closed when any real engine default file exists: a live
# daemon on this machine must never lose its channel to a test. Structural
# cases never execute stop_audio.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_HOST_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"   # hosts/herdr/tts-plugin

# Private /tmp for the literal engine-default paths the stop loop touches.
# The canary file proves the tmpfs mount actually happened: every writer
# that touches the /tmp/agent-tts-* literals must verify it first, because
# an unshared-but-unmounted namespace still sees the REAL /tmp and a plant
# or teardown there would mutate live daemon state.
if [[ -z "${HERDR_TTS_STOP_NS:-}" ]]; then
  if command -v unshare >/dev/null 2>&1 && unshare -rm true >/dev/null 2>&1; then
    # TMPDIR resets to the namespace's fresh /tmp: an outer TMPDIR path is
    # covered by the tmpfs mount and mktemp would fail on it.
    exec unshare -rm env CASES="${CASES:-}" bash -c '
      mount -t tmpfs tmpfs /tmp || exit 1
      : > /tmp/.stop-cases-private-tmp
      exec env HERDR_TTS_STOP_NS=1 TMPDIR=/tmp bash "$1"
    ' _ "$0"
  fi
fi
NS_CANARY=/tmp/.stop-cases-private-tmp
ns_is_private() {
  [[ "${HERDR_TTS_STOP_NS:-}" == 1 && -f "$NS_CANARY" ]]
}

SANDBOX_ROOT="$(mktemp -d)"
trap 'rm -rf "$SANDBOX_ROOT"' EXIT

sandbox_setup() {
  SANDBOX="$SANDBOX_ROOT/$1"
  mkdir -p "$SANDBOX/data/herdr-tts/venv/bin" "$SANDBOX/config" "$SANDBOX/state" \
    "$SANDBOX/home" "$SANDBOX/cache" "$SANDBOX/run" "$SANDBOX/tmp" "$SANDBOX/bin"
  export HOME="$SANDBOX/home" TMPDIR="$SANDBOX/tmp" PYTHONDONTWRITEBYTECODE=1
  export XDG_CACHE_HOME="$SANDBOX/cache" XDG_RUNTIME_DIR="$SANDBOX/run"
  export HERDR_PLUGIN_ROOT="$REPO_HOST_DIR" HERDR_CONFIG_DIR="$SANDBOX/config"
  export HERDR_TTS_CONFIG_FILE="$SANDBOX/config/herdr-tts/config.env"
  export HERDR_TTS_SNOOZE_FILE="$SANDBOX/snooze.json"
  export HERDR_TTS_DAEMON_PID_FILE="$SANDBOX/daemon.pid"
  export HERDR_TTS_DAEMON_LOG="$SANDBOX/daemon.log"
  export HERDR_TTS_SUPERVISOR_STOP_FILE="$SANDBOX/supervisor.stop"
  export HERDR_TTS_VOICES_FILE="$SANDBOX/voices.json"
  export HERDR_TTS_KEYMAP_FILE="$SANDBOX/keymap.json"
  # Engine channel files resolve sandbox-local (smoke-suite new_env pattern).
  export HERDR_TTS_LOCK_FILE="$SANDBOX/engine.lock"
  export HERDR_TTS_PID_FILE="$SANDBOX/engine.pid"
  export HERDR_TTS_IPC_SOCKET="$SANDBOX/engine.sock"
  export HERDR_TTS_RADIO_STATE_FILE="$SANDBOX/radio.state"
  # notify_herdr stays local: a stubbed herdr CLI wins over the real one.
  printf '#!/usr/bin/env bash\nexit 0\n' > "$SANDBOX/bin/herdr"
  chmod +x "$SANDBOX/bin/herdr"
  STUB_LOG="$SANDBOX/stub.log"
  cat > "$SANDBOX/data/herdr-tts/venv/bin/python" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
if [[ -n "${STUB_OUT:-}" ]]; then echo "$STUB_OUT"; fi
exit "${STUB_EXIT:-0}"
STUB
  chmod +x "$SANDBOX/data/herdr-tts/venv/bin/python"
}

# in_host <snippet> [args...]: runs the snippet in a fresh bash with
# bin/herdr-tts SOURCED (functions only, no dispatch) inside the sandbox.
in_host() {
  local snippet="$1"
  shift
  XDG_DATA_HOME="$SANDBOX/data" XDG_CONFIG_HOME="$SANDBOX/config" \
  XDG_STATE_HOME="$SANDBOX/state" STUB_LOG="$STUB_LOG" \
  STUB_OUT="${STUB_OUT:-}" STUB_EXIT="${STUB_EXIT:-0}" \
  PATH="$SANDBOX/bin:$PATH" \
  bash -c 'HOST="$1"; shift; ARGS=("$@"); set --; source "$HOST/bin/herdr-tts"; set -- "${ARGS[@]}"; '"$snippet" \
    _ "$REPO_HOST_DIR" "$@"
}

# plant_listener <socket-path>: a live bound+listening AF_UNIX socket, the
# faithful stand-in for a running engine daemon's control channel. Prints
# the listener pid on stdout; rc 1 when the bind fails (path taken) or the
# listener dies — the caller must NOT proceed with a missing plant.
plant_listener() {
  local sock="$1" pid
  # stdout/stderr leave the command-substitution pipe: a backgrounded
  # python holding it open would hang the $( ) capture forever.
  python3 - "$sock" > /dev/null 2>&1 <<'PY' &
import socket, sys, time
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(sys.argv[1])
srv.listen(8)
time.sleep(3600)
PY
  pid=$!
  local i
  for (( i = 0; i < 40; i++ )); do
    [[ -S "$sock" ]] && { printf '%s\n' "$pid"; return 0; }
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.05
  done
  kill "$pid" 2>/dev/null || true
  return 1
}

stop_audio_body() {  # comment-stripped executable body of stop_audio()
  sed -n '/^stop_audio() {/,/^}/p' "$REPO_HOST_DIR/bin/herdr-tts" | sed '/^[[:space:]]*#/d'
}

# ── S1: the stop must leave every engine channel reachable ──────────────
case__stop_keeps_engine_channels_reachable() {
  if ns_is_private; then
    : # private /tmp: the /tmp/agent-tts-* literals are ours to plant.
  elif [[ -e /tmp/agent-tts-player.sock || -e /tmp/agent-tts-current.pid \
          || -e /tmp/agent-tts-playing.lock ]]; then
    echo "refusing: real engine default channel files present and /tmp is not private" >&2
    return 1
  fi
  sandbox_setup s1_reachable

  # A live daemon on the plugin channel and one on the engine-default
  # channel, exactly the observed stuck-talking topology. The /tmp plant
  # runs FIRST: it fails closed when the path is already taken, before any
  # other literal is written.
  local herdr_listener default_listener
  herdr_listener="$(plant_listener "$SANDBOX/engine.sock")" || return 1
  default_listener="$(plant_listener /tmp/agent-tts-player.sock)" \
    || { kill "$herdr_listener" 2>/dev/null || true; return 1; }
  # The engine-default daemon's lock/pid markers exist too (informational
  # files owned by that daemon; a wedged-kill needs the pid marker).
  printf '%s\n' "$default_listener" > /tmp/agent-tts-current.pid
  : > /tmp/agent-tts-playing.lock
  # A playing child recorded in the plugin's pid/lock pair, TERM-able.
  sleep 60 &
  local player_pid=$!
  printf '%s\n' "$player_pid" > "$SANDBOX/engine.pid"
  printf '%s\n' "$player_pid" > "$SANDBOX/engine.lock"

  local rc=0
  in_host 'stop_audio' > "$SANDBOX/out" 2> "$SANDBOX/err" || rc=$?
  local failed=0
  kill "$herdr_listener" "$default_listener" 2>/dev/null || true

  # Delivery: the stop command fired on BOTH channels (673f901c sweep kept).
  [[ "$(grep -c -- '--ipc-cmd stop' "$STUB_LOG")" -eq 2 ]] || failed=1
  # User-facing stop result preserved: acknowledgment + clean exit.
  [[ $rc -eq 0 ]] || failed=1
  grep -q 'Audio stopped' "$SANDBOX/out" || failed=1
  # S1 core: both socket files survive — every later stop can still reach
  # the actual player.
  [[ -S "$SANDBOX/engine.sock" ]] || failed=1
  [[ -S /tmp/agent-tts-player.sock ]] || failed=1
  # S1: the engine-default daemon's markers survive (socket, pid, lock).
  [[ -f /tmp/agent-tts-current.pid ]] || failed=1
  [[ -f /tmp/agent-tts-playing.lock ]] || failed=1
  # Plugin mutex semantics preserved: pidfile + lock cleared, player TERM'd.
  [[ ! -e "$SANDBOX/engine.pid" && ! -e "$SANDBOX/engine.lock" ]] || failed=1
  local wait_rc=0
  wait "$player_pid" 2>/dev/null || wait_rc=$?
  [[ $wait_rc -eq 143 ]] || { failed=1; kill "$player_pid" 2>/dev/null || true; }

  if ns_is_private; then
    rm -f /tmp/agent-tts-player.sock /tmp/agent-tts-current.pid /tmp/agent-tts-playing.lock 2>/dev/null || true
  fi
  return $failed
}

# ── S1 pin: stop_audio never unlinks engine channel files ───────────────
case__stop_rm_sweeps_only_plugin_lock_and_pid() {
  local body rm_lines
  body="$(stop_audio_body)"
  [[ -n "$body" ]] || return 1
  rm_lines="$(grep 'rm -f' <<<"$body")"
  [[ -n "$rm_lines" ]] || return 1
  grep -q 'LOCK_FILE' <<<"$rm_lines" || return 1
  grep -q 'PID_FILE' <<<"$rm_lines" || return 1
  ! grep -q 'IPC_SOCKET' <<<"$rm_lines"
  ! grep -q 'agent-tts-player' <<<"$rm_lines"
  ! grep -q 'agent-tts-playing' <<<"$rm_lines"
  ! grep -q 'agent-tts-current' <<<"$rm_lines"
}

# ── PRESERVE: the stop still attempts BOTH engine channels ──────────────
case__stop_attempts_both_engine_channels() {
  local body
  body="$(stop_audio_body)"
  grep -q 'for sock in "$IPC_SOCKET" /tmp/agent-tts-player.sock' <<<"$body" || return 1
  grep -q -- '--ipc-cmd stop' <<<"$body"
}

main() {
  local all=""
  local fn
  while IFS= read -r fn; do
    all="$all ${fn#case__}"
  done < <(declare -F | awk '{print $3}' | grep '^case__' | sort)

  local wanted="${CASES:-$all}"
  local fail=0
  local name
  for name in $wanted; do
    echo "CASE $name START"
    if "case__$name"; then
      echo "CASE $name OK"
    else
      echo "CASE $name FAIL"
      fail=1
    fi
  done
  exit $fail
}

main "$@"
