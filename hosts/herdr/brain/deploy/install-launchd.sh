#!/usr/bin/env bash
# herdr-brain — macOS launchd installer (S8, doc 11 fase 7).
#
# Renders deploy/herdr-brain.plist.template with the values discovered
# in THIS shell (the installer's full environment, mirroring the
# systemd installer's discipline) and loads it with launchctl. The
# brain never runs launchctl itself; only this operator-run script does.
#
# Usage: deploy/install-launchd.sh   (from the brain checkout root)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$(cd "$HERE/.." && pwd)"
PYTHON="$INSTALL_DIR/.venv/bin/python"
PLIST_DEST="${XDG_STATE_HOME:-$HOME/.local/state}/herdr-brain"
LABEL="dev.herdr.brain"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"

[[ -x "$PYTHON" ]] || { echo "ERROR: no venv interpreter at $PYTHON (run the bootstrap first)." >&2; exit 1; }

# The values behind the template's tokens. HERDR_BIN/HERDR_TTS_HOME come
# from the environment the installer is run in (the systemd unit bakes
# in the same two); ENV_FILE is the operator's private env file — its
# PATH is baked into the plist (the wrapper sources it at start), its
# VALUES never are (PN-16 S1: launchd has no EnvironmentFile key).
HERDR_BIN="${HERDR_BIN:-$(command -v herdr || echo herdr)}"
HERDR_TTS_HOME="${HERDR_TTS_HOME:-$(cd "$INSTALL_DIR/.." && pwd)/tts-plugin}"
PORT="${HERDR_BRAIN_PORT:-8741}"
ENV_FILE="${HERDR_BRAIN_ENV_FILE:-$HOME/.config/herdr-brain/env}"

die() { echo "ERROR: $*" >&2; exit 1; }

# Fail closed BEFORE touching anything (EXT-3): `&`, `|` and `\` are sed
# syntax in render() and `<`, `>`, `&` are XML syntax, so a value holding
# one would render a wrong or unparseable plist without any error.
check_plist_safe() { # $1 = name, $2 = value
  case "$2" in
    *[\&\|\<\>\\]*|*[[:cntrl:]]*)
      die "$1 value '$2' contains one of & | < > \\ or a control character and cannot be represented in the plist; use a path without them." ;;
  esac
}
check_plist_safe INSTALL_DIR "$INSTALL_DIR"
check_plist_safe HERDR_BIN "$HERDR_BIN"
check_plist_safe HERDR_TTS_HOME "$HERDR_TTS_HOME"
check_plist_safe HERDR_BRAIN_ENV_FILE "$ENV_FILE"
check_plist_safe STATE_DIR "$PLIST_DEST"
# The interpreter path is the only value the /bin/sh wrapper parses.
case "$INSTALL_DIR" in
  *[[:space:]\$\`\"\'\(\)\;\*\?\{\}\#\[]*)
    die "INSTALL_DIR value '$INSTALL_DIR' contains whitespace or a shell metacharacter; the agent's /bin/sh wrapper cannot run it. Install under a path without them." ;;
esac
case "$PORT" in
  ''|*[!0-9]*) die "HERDR_BRAIN_PORT value '$PORT' is not a port number." ;;
esac

SRC="$HERE/herdr-brain.plist.template"
unknown="$(grep -oE '@[A-Z][A-Z_]*@' "$SRC" | sort -u \
  | grep -vxE '@(INSTALL_DIR|PYTHON|PORT|HERDR_BIN|TTS_HOME|ENV_FILE|STATE_DIR)@' \
  | tr '\n' ' ' || true)"
[[ -z "$unknown" ]] || die "the template carries placeholders this installer does not know: ${unknown}— nothing was written."

mkdir -p "$HOME/Library/LaunchAgents" "$PLIST_DEST"

if [[ -f "$ENV_FILE" ]]; then
  chmod 600 "$ENV_FILE"
  # Presence only: the value is never read into this shell nor printed.
  grep -qE '^[[:space:]]*(export[[:space:]]+)?GLM_API_KEY=["'\'']?[^"'\''[:space:]]' "$ENV_FILE" \
    || echo "WARNING: no GLM_API_KEY in $ENV_FILE: /ask will answer 503" \
            "until you add it there." >&2
else
  echo "WARNING: env file $ENV_FILE does not exist — the agent would start" \
       "without it and crash-loop on the missing source; create it first." >&2
fi

render() {
  local out="$DEST"
  sed \
    -e "s|@INSTALL_DIR@|$INSTALL_DIR|g" \
    -e "s|@PYTHON@|$PYTHON|g" \
    -e "s|@PORT@|$PORT|g" \
    -e "s|@HERDR_BIN@|$HERDR_BIN|g" \
    -e "s|@TTS_HOME@|$HERDR_TTS_HOME|g" \
    -e "s|@ENV_FILE@|$ENV_FILE|g" \
    -e "s|@STATE_DIR@|$PLIST_DEST|g" \
    "$SRC" > "$out"
  chmod 0644 "$out"
  echo "wrote $out"
}

render
echo "load it yourself (the repo never runs launchctl):"
echo "  launchctl bootstrap gui/\$(id -u) $DEST"
echo "  launchctl enable gui/\$(id -u)/$LABEL"
echo "the brain starts at login and restarts on failure (KeepAlive)."
