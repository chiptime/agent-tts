#!/usr/bin/env bash
# voice-stack MQ-05 — daemon lifecycle and supervision test harness
# Protocol: CASE <name> START / OK | FAIL
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_HOST_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"   # hosts/herdr/tts-plugin

SANDBOX_ROOT="$(mktemp -d)"
trap 'rm -rf "$SANDBOX_ROOT"' EXIT

sandbox_setup() {
  SANDBOX="$SANDBOX_ROOT/$1"
  mkdir -p "$SANDBOX/data/herdr-tts/venv/bin" "$SANDBOX/config/herdr-tts" "$SANDBOX/state/herdr-tts" "$SANDBOX/watchlocks"
  STUB_LOG="$SANDBOX/stub.log"
  cat > "$SANDBOX/data/herdr-tts/venv/bin/python" <<'STUB'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_LOG"
if [[ -n "${STUB_OUT:-}" ]]; then echo "$STUB_OUT"; fi
exit "${STUB_EXIT:-0}"
STUB
  chmod +x "$SANDBOX/data/herdr-tts/venv/bin/python"
}

in_host() {
  local snippet="$1"
  shift
  XDG_DATA_HOME="$SANDBOX/data" XDG_CONFIG_HOME="$SANDBOX/config" \
  XDG_STATE_HOME="$SANDBOX/state" STUB_LOG="$STUB_LOG" \
  STUB_OUT="${STUB_OUT:-}" STUB_EXIT="${STUB_EXIT:-0}" \
  HERDR_TTS_SMOKE=1 \
  HERDR_TTS_CONFIG_FILE="$SANDBOX/config/herdr-tts/config.env" \
  HERDR_TTS_VOICES_FILE="$SANDBOX/config/herdr-tts/voices.json" \
  HERDR_TTS_DAEMON_PID_FILE="$SANDBOX/daemon.pid" \
  HERDR_TTS_SUPERVISOR_STOP_FILE="$SANDBOX/state/herdr-tts/daemon-supervisor.stop" \
  HERDR_TTS_DAEMON_LOG="$SANDBOX/state/herdr-tts/daemon.log" \
  HERDR_TTS_AUDIO_RETENTION_DAYS="${HERDR_TTS_AUDIO_RETENTION_DAYS:-0}" \
  HERDR_TTS_LOCK_FILE="$SANDBOX/engine.lock" \
  HERDR_TTS_PID_FILE="$SANDBOX/engine.pid" \
  HERDR_TTS_IPC_SOCKET="$SANDBOX/engine.sock" \
  HERDR_TTS_WATCHER_LOCK_DIR="$SANDBOX/watchlocks" \
  bash -c 'HOST="$1"; shift; ARGS=("$@"); set --; source "$HOST/bin/herdr-tts"; set -- "${ARGS[@]}"; '"$snippet" \
    _ "$REPO_HOST_DIR" "$@"
}

case__daemon_takeover_spares_unrelated_process() {
  sandbox_setup takeover_spares
  sleep 60 &
  local unrelated_pid=$!
  echo "$unrelated_pid" > "$SANDBOX/daemon.pid"

  in_host 'daemon_takeover' || {
    kill "$unrelated_pid" 2>/dev/null || true
    return 1
  }

  local is_alive=0
  kill -0 "$unrelated_pid" 2>/dev/null && is_alive=1
  kill "$unrelated_pid" 2>/dev/null || true

  # The unrelated process MUST have survived daemon_takeover
  [[ $is_alive -eq 1 ]] || return 1

  # The pidfile must now hold a new PID
  local new_pid
  new_pid="$(cat "$SANDBOX/daemon.pid" 2>/dev/null || true)"
  [[ -n "$new_pid" && "$new_pid" != "$unrelated_pid" ]] || return 1
}

# PN-40: the takeover must not lose the pid file to the old daemon's late
# cleanup. The old daemon's EXIT trap removes $DAEMON_PID_FILE; a takeover
# that writes its own pid while the old daemon is still dying lets that rm
# land AFTER the write, leaving a live daemon with no pid file (/health
# then reports degraded while the daemon is alive). daemon_takeover must
# wait for the old daemon to be GONE before writing its own pid.
case__daemon_takeover_waits_for_old_daemon_exit() {
  sandbox_setup takeover_waits
  local pidfile="$SANDBOX/daemon.pid"
  # Fake old daemon: its cmdline mentions herdr-tts (passes the takeover
  # guard) and, on TERM, its "cleanup" sleeps 0.6s — longer than the old
  # blind 0.3s grace — before removing the pid file: the ordering bug.
  # Short sleeps keep the loop TERM-interruptible (bash defers traps until
  # the current external command finishes, so a bare `sleep 1` would delay
  # the cleanup beyond this test's assertion window).
  bash -c ': "herdr-tts fake daemon"; trap "sleep 0.6; rm -f '"$pidfile"'; exit 0" TERM; while :; do sleep 0.2; done' &
  local old_pid=$!
  printf '%s\n' "$old_pid" > "$pidfile"
  sleep 0.2 # let the fake daemon settle (trap installed)

  in_host 'daemon_takeover' || {
    kill -9 "$old_pid" 2>/dev/null || true
    return 1
  }

  # Past the old daemon's late-cleanup moment (~0.6s after TERM): the pid
  # file must EXIST and hold a pid other than the old one. With a blind
  # 0.3s grace the old daemon's rm deletes the new write → FAIL.
  local content="" failed=0
  sleep 0.7
  content="$(cat "$pidfile" 2>/dev/null || true)"
  [[ -n "$content" && "$content" != "$old_pid" ]] || failed=1

  kill -9 "$old_pid" 2>/dev/null || true
  return $failed
}

case__daemon_stop_clean() {
  sandbox_setup stop_clean

  # 1. When no pidfile exists
  local out
  out="$(in_host 'res=""; daemon_stop_running res; echo "res=$res"')" || return 1
  [[ "$out" == "res=none" ]] || return 1

  # 2. When pidfile has a dead PID
  echo 99999999 > "$SANDBOX/daemon.pid"
  out="$(in_host 'res=""; daemon_stop_running res; echo "res=$res"')" || return 1
  [[ "$out" == "res=none" ]] || return 1

  # Supervisor stop flag was armed during deliberate stop
  [[ -f "$SANDBOX/state/herdr-tts/daemon-supervisor.stop" ]] || return 1
}

case__daemon_supervisor_respects_stop_flag() {
  sandbox_setup supervisor_flag
  local flag="$SANDBOX/state/herdr-tts/daemon-supervisor.stop"

  # 1. No flag -> should relaunch (rc 0)
  rm -f "$flag"
  in_host 'daemon_supervisor_should_relaunch 0' || return 1

  # 2. Flag present -> should NOT relaunch (rc 1)
  touch "$flag"
  local rc=0
  in_host 'daemon_supervisor_should_relaunch 0' || rc=$?
  [[ $rc -eq 1 ]] || return 1

  # Flag was consumed (one-shot)
  [[ ! -f "$flag" ]] || return 1

  # 3. Subsequent call -> back to relaunch (rc 0)
  in_host 'daemon_supervisor_should_relaunch 0' || return 1
}

case__daemon_audio_prune_throttled() {
  sandbox_setup audio_prune
  local stamp="$SANDBOX/state/herdr-tts/last-audio-prune"
  rm -f "$stamp"

  # 1. Retention active (7 days) -> first call performs prune and touches stamp
  HERDR_TTS_AUDIO_RETENTION_DAYS=7 in_host 'audio_store_prune' || return 1
  [[ -f "$stamp" ]] || return 1
  grep -q 'audio_store.prune_expired' "$STUB_LOG" || return 1
  local count1
  count1="$(grep -c 'audio_store.prune_expired' "$STUB_LOG")"
  [[ "$count1" -eq 1 ]] || return 1

  # 2. Immediate second call -> throttled by hourly gate, no new prune spawn
  HERDR_TTS_AUDIO_RETENTION_DAYS=7 in_host 'audio_store_prune' || return 1
  local count2
  count2="$(grep -c 'audio_store.prune_expired' "$STUB_LOG")"
  [[ "$count2" -eq 1 ]] || return 1

  # 3. Stamp mtime aged past 3600 seconds -> prune runs again
  touch -d '2 hours ago' "$stamp"
  HERDR_TTS_AUDIO_RETENTION_DAYS=7 in_host 'audio_store_prune' || return 1
  local count3
  count3="$(grep -c 'audio_store.prune_expired' "$STUB_LOG")"
  [[ "$count3" -eq 2 ]] || return 1
}

# ── PN-38: stop_audio must not touch the watcher fleet ──
# Root cause of duplicated announcements: stop_audio ran
# `pkill -f "herdr agent wait"` + removed the watcher liveness locks on
# EVERY audio stop (speak/play), so the run_daemon sweep respawned a
# second watch_agent_pane per pane and both watchers announced the next
# pane event (the gate's debounce has no cross-process lock).
case__stop_audio_spares_watchers_and_locks() {
  sandbox_setup stop_spares_watchers
  # Stub the herdr CLI so notify_herdr stays local (no desktop/ntfy side effects).
  mkdir -p "$SANDBOX/bin"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$SANDBOX/bin/herdr"
  chmod +x "$SANDBOX/bin/herdr"

  # A live watcher waiter: cmdline matches the historic pkill pattern,
  # like the real `herdr agent wait` child of a watch_agent_pane subshell.
  bash -c 'exec -a "herdr agent wait 99:1 --until done" sleep 60' &
  local waiter_pid=$!
  # A watcher subshell (any live pid) recorded in its liveness lock.
  sleep 60 &
  local watcher_pid=$!
  printf '%s\n' "$watcher_pid" > "$SANDBOX/watchlocks/herdr-tts-watcher-99_1.lock"

  # Engine playback state the stop must still clear (stop semantics kept).
  sleep 60 &
  local engine_pid=$!
  printf '%s\n' "$engine_pid" > "$SANDBOX/engine.pid"
  : > "$SANDBOX/engine.lock"

  PATH="$SANDBOX/bin:$PATH" in_host 'stop_audio >/dev/null' || {
    kill "$waiter_pid" "$watcher_pid" "$engine_pid" 2>/dev/null || true
    return 1
  }

  local failed=0
  # 1. The watcher liveness lock SURVIVES (the sweep must not respawn).
  [[ -f "$SANDBOX/watchlocks/herdr-tts-watcher-99_1.lock" ]] || failed=1
  # 2. The recorded watcher subshell is still alive.
  kill -0 "$watcher_pid" 2>/dev/null || failed=1
  # 3. The waiting child was not pkilled.
  kill -0 "$waiter_pid" 2>/dev/null || failed=1
  # 4. Engine stop semantics preserved: pidfile + lock cleared, engine TERM'd.
  [[ ! -e "$SANDBOX/engine.pid" && ! -e "$SANDBOX/engine.lock" ]] || failed=1

  kill "$waiter_pid" "$watcher_pid" "$engine_pid" 2>/dev/null || true
  return $failed
}

case__stop_audio_has_no_watcher_cleanup() {
  # Structural pin (same trust level as the sibling event gates): the
  # audio-stop path never reaps watchers or sweeps their locks; only the
  # daemon-exit cleanup owns watcher reaping. Comment lines are stripped:
  # the pin asserts executable code, not prose.
  local body cleanup_body
  body="$(sed -n '/^stop_audio() {/,/^}/p' "$REPO_HOST_DIR/bin/herdr-tts" | sed '/^\s*#/d')"
  ! grep -q 'herdr agent wait' <<<"$body" || return 1
  ! grep -q 'herdr-tts-watcher' <<<"$body" || return 1

  cleanup_body="$(sed -n '/^  cleanup() {/,/^  }$/p' "$REPO_HOST_DIR/bin/herdr-tts")"
  grep -q 'herdr agent wait' <<<"$cleanup_body" || return 1
  grep -q 'herdr-tts-watcher' <<<"$cleanup_body" || return 1
  # The sweep builds locks through the shared helper (env-overridable dir).
  grep -q 'watcher_lock_file' "$REPO_HOST_DIR/bin/herdr-tts" || return 1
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
