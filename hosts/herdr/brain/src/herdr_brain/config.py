"""Environment-driven configuration for herdr-brain.

Every knob is overridable through environment variables so the service can run
on any machine; defaults point at the verified live layout (the herdr-tts
repo with its versioned CLI surface). Secrets (GLM_API_KEY) are only read
from the environment and must never be committed.
"""

from __future__ import annotations

import os
import ipaddress
from dataclasses import dataclass, field as dataclass_field
from pathlib import Path
from typing import Optional, Union
from urllib.parse import urlsplit

from .audit import AUDIT_CONTENTS, DEFAULT_AUDIT_CONTENT
from .pairing import DEFAULT_STATE_DIR

DEFAULT_GLM_BASE_URL = "https://api.z.ai/api/paas/v4/"
DEFAULT_GLM_MODEL = "glm-5"

# AT-11 design Decision 4 port knob: HERDR_BRAIN_PORT -> persisted config
# (<config>/herdr-brain/config.env, key HERDR_BRAIN_PORT) -> this default.
# Mirrors tools/herdr_onboarding/resolve.py: the installed brain package
# cannot import the monorepo-root tools module without adding a runtime
# dependency, which design Decision 1 forbids.
DEFAULT_BRAIN_PORT = 8741

# Crew federation (S7): the TLS listener's own port and bind. A dedicated
# second listener keeps the pinned mTLS out of the PWA port entirely; a
# solo brain never binds it (crew_runtime.listener_kwargs returns None).
DEFAULT_CREW_PORT = 8747
DEFAULT_CREW_HOST = "127.0.0.1"

# Verified live layout: herdr-tts is the speech backend, consumed ONLY
# through its versioned CLI surface (contract v1). The home points at the
# herdr-tts repo root; the CLI derives everything else (including its own
# venv) internally. The default DERIVES from the installation location
# (sibling rule below) — a hardcoded machine path is never used.
TTS_SURFACE_BIN = "bin/herdr-tts"

# Sibling rule, mirroring tools/herdr_onboarding/resolve.py: ascend from
# this module's resolved real location and take the first directory
# carrying the monorepo marker. Mirrored locally (not imported) because
# design Decision 1 forbids runtime dependencies from the installed
# brain package — see the resolve.py module docstring.
_MONOREPO_MARKER = Path("hosts/herdr/tts-plugin")
_ROOT_ASCEND_MAX = 6


def _default_tts_home(start: Optional[Union[str, Path]] = None) -> Path:
    """Default tts-plugin home from the installation location.

    Ascends from ``start`` (by default this module's resolved real
    directory) up to :data:`_ROOT_ASCEND_MAX` levels and returns the
    first ``<candidate>/hosts/herdr/tts-plugin`` directory. Fails loudly
    when the marker cannot be found (a standalone brain install must set
    ``HERDR_TTS_HOME``) — consistent with the fail-loud rule for the STT
    backend below.
    """
    if start is not None:
        candidate = Path(start).resolve()
    else:
        candidate = Path(__file__).resolve().parent
    for _ in range(_ROOT_ASCEND_MAX):
        home = candidate / _MONOREPO_MARKER
        if home.is_dir():
            return home
        if candidate.parent == candidate:
            break
        candidate = candidate.parent
    raise ValueError(
        "cannot derive the default tts-plugin home: no monorepo marker "
        f"({_MONOREPO_MARKER}) within {_ROOT_ASCEND_MAX} levels of this "
        "installation; set HERDR_TTS_HOME to the tts-plugin root"
    )

DEFAULT_AUDIO_DIR = "~/.local/state/herdr-brain/audio"

DEFAULT_TTS_VOICE = "elvira"
DEFAULT_TTS_RATE = "+0%"
# Length capping is herdr-tts's own concern now (surface v1 has no
# --max-chars; its default is unlimited so full answers render).
DEFAULT_TTS_TIMEOUT_S = 240

# Conservative cap: reading more lines than the viewport scrolls the
# operator's real screen for alt-screen agents (herdr caveat).
MAX_SCREEN_LINES = 60
DEFAULT_SCREEN_LINES = 40
# Explicit full-screen reads (GET /screen) read scrollback instead; the
# larger window is justified by explicit user intent to READ, not glance.
MAX_BACKLOG_LINES = 120

DEFAULT_PROMPT_TIMEOUT_MS = 180_000
DEFAULT_MAX_TOOL_ROUNDS = 4

# Approval gate window (PRD-action-approval-gate §6): lazy server-side
# expiry check on every gate touch — no background timer thread.
DEFAULT_APPROVAL_TIMEOUT_S = 60

# Hub is model-free in this process; engine is the legacy external worker
# and builtin explicitly opts into in-process inference.
DEFAULT_STT_BACKEND = "hub"
STT_BACKENDS = ("hub", "engine", "builtin")
DEFAULT_WHISPER_WS_URL = "ws://127.0.0.1:8765/ws/transcribe"
DEFAULT_WHISPER_HEALTH_URL = "http://127.0.0.1:8766/health"

# Local opencode server (the process that owns the agent sessions, started
# by the user as `opencode web --port 4096`). Brain answers an agent's
# approval dialog through its permission API because herdr refuses a prompt
# to a blocked agent.
DEFAULT_OPENCODE_URL = "http://127.0.0.1:4096"

# Speech-to-text (faster-whisper). HARD RULE: the model is never
# auto-downloaded — `python -m herdr_brain.stt pull` is the only download
# path. stt_warmup=False (tests) disables the boot warmup thread entirely:
# without warmup the model can never load through HTTP, because /transcribe
# only transcribes once the state is READY and only warmup() sets READY.
DEFAULT_STT_MODEL = "small"
DEFAULT_STT_DEVICE = "auto"
DEFAULT_STT_COMPUTE = "auto"

# Legacy builtin live-model settings; the default hub backend ignores them.
DEFAULT_LIVE_STT_MODEL = "large-v3"
# D13: share the GPU (with Qwen) using the lowest-memory compute type that
# keeps live partials; degrade to the fallback model when VRAM is short.
DEFAULT_LIVE_STT_DEVICE = "cuda"
DEFAULT_LIVE_STT_COMPUTE = "int8_float16"
DEFAULT_LIVE_STT_FALLBACK_MODEL = "small"

# Local semantic turn completion (PRD-05 FR-02 amended, D18). Smart Turn
# v3.2 CPU ONNX, audio-native and local-only; ADVISORY, never the turn
# decision owner (D3). Default OFF until the Pixel no-cut evidence exists;
# the weights are runtime state (never the repository) pulled by
# scripts/fetch-smart-turn.sh. Threshold 0.5 mirrors the reference.
DEFAULT_SMART_TURN_MODEL = str(
    Path(DEFAULT_STATE_DIR).expanduser()
    / "models"
    / "smart-turn-v3.2-cpu.onnx"
)
DEFAULT_SMART_TURN_ENABLED = False
DEFAULT_SMART_TURN_THRESHOLD = 0.5

# Reader (formatted conversation rendering). Distinct from tts_timeout_s
# (240 s, calibrated for speech): an interactive reader turn is a fast
# local transform, so 30 s bounds a hung renderer without pinning the
# reader semaphore for minutes.
DEFAULT_READER_TIMEOUT_S = 30
DEFAULT_READER_CONCURRENCY = 2

# Announcement digest length (product decision 2026-09-25): the digest
# detail carries up to this many chars (preferring a sentence boundary),
# and the SAME clipped string is both the SSE text payload and the spoken
# announcement — audio and visual always match.
DEFAULT_ANNOUNCE_MAX_CHARS = 300

# On-demand context (consult) wiring (T9; PRD herdr-brain-on-demand-
# context): every knob is OPTIONAL — None/0 means "the module default"
# (stores beside the audio dir, provider env/default paths, engine
# constants). The budget/threshold numbers MUST stay in sync with
# queryfsm.DEFAULT_BUDGET_SECONDS / DEFAULT_NARROW_* (config cannot
# import queryfsm without an import cycle through evidence->herdr).
DEFAULT_CONSULT_BUDGET_S = 60.0

#: Cache-warn TTL default (doc 08: a 5-minute cache window). Kept in
#: sync with webpush.cachewarn.DEFAULT_TTL_S; this copy is the knob
#: the operator's env overrides.
DEFAULT_CACHEWARN_TTL_S = 300.0
DEFAULT_CONSULT_NARROW_ITEMS = 4000
DEFAULT_CONSULT_NARROW_CHARS = 500_000

# Max span (in days) for EXPLICIT consult periods (product decision
# 2026-09-30). Kept deliberately simple: a POSITIVE int only — there is
# no "0/negative = unlimited" spelling; non-positive values fail loudly
# at load time instead of silently disabling the cap. Natural periods
# are unaffected (inherently bounded). Must stay in sync with
# queryfsm.DEFAULT_MAX_SPAN (same import-cycle rule as above).
DEFAULT_CONSULT_MAX_SPAN_DAYS = 60


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings resolved from the environment."""

    herdr_bin: str
    glm_api_key: Optional[str]
    glm_base_url: str
    glm_model: str
    tts_home: Path
    tts_bin: Path
    tts_voice: str
    tts_rate: str
    tts_timeout_s: int
    audio_dir: Path
    prompt_timeout_ms: int
    max_tool_rounds: int
    approval_timeout_s: int
    screen_lines: int
    stt_model: str
    stt_device: str
    stt_compute: str
    stt_warmup: bool
    # Reader knobs are appended WITH defaults: every pre-existing field is
    # non-default and tests construct Settings(**SETTINGS_KWARGS), so a
    # required field here would break every existing construction (and
    # dataclass ordering forbids non-default after default anyway).
    reader_timeout_s: int = DEFAULT_READER_TIMEOUT_S
    reader_concurrency: int = DEFAULT_READER_CONCURRENCY
    announce_max_chars: int = DEFAULT_ANNOUNCE_MAX_CHARS
    # Consult (on-demand context) overrides — appended WITH defaults,
    # same ordering rule as the reader knobs above. None = module
    # default (derived paths / provider env+default resolution).
    consult_budget_s: float = DEFAULT_CONSULT_BUDGET_S
    consult_narrow_items: int = DEFAULT_CONSULT_NARROW_ITEMS
    consult_narrow_chars: int = DEFAULT_CONSULT_NARROW_CHARS
    consult_max_span_days: int = DEFAULT_CONSULT_MAX_SPAN_DAYS
    # Cache-warn TTL (S5): how long an agent's hot context survives
    # after its last activity, in seconds. Agents with 1 h prompt
    # caches set 3600 and stop being warned twelve times an hour.
    cachewarn_ttl_s: float = DEFAULT_CACHEWARN_TTL_S
    report_db: Optional[str] = None
    followup_db: Optional[str] = None
    opencode_db: Optional[str] = None
    claude_root: Optional[str] = None
    antigravity_root: Optional[str] = None
    engram_db: Optional[str] = None
    # Appended with a default like the reader knobs: tests construct
    # Settings(**SETTINGS_KWARGS), so a required field would break every
    # existing construction.
    brain_port: int = DEFAULT_BRAIN_PORT
    stt_backend: str = DEFAULT_STT_BACKEND
    whisper_ws_url: str = DEFAULT_WHISPER_WS_URL
    whisper_health_url: str = DEFAULT_WHISPER_HEALTH_URL
    # Crew federation (S7): appended WITH defaults like every knob above
    # (tests construct Settings(**SETTINGS_KWARGS)). The crew listener
    # is built from these only when the roster declares a crew.
    crew_port: int = DEFAULT_CREW_PORT
    crew_host: str = DEFAULT_CREW_HOST
    # Shared secret for POST /approval/{id}/action (ntfy action buttons,
    # F5 / HT-04). Empty = no auth (the pre-F5 behaviour). repr=False keeps
    # it out of every log line that prints Settings.
    approval_token: str = dataclass_field(default="", repr=False)
    # Where the local opencode server listens (see DEFAULT_OPENCODE_URL).
    # Defaulted like every field above it: tests build Settings(**kwargs).
    opencode_url: str = DEFAULT_OPENCODE_URL
    # Second (v2) opencode server for origin-aware permission routing
    # (oc2p M4a). Disabled by default: None keeps every boot exactly the
    # single-server behavior it always had. May embed Basic auth userinfo
    # (http://opencode:<password>@host:port) — the real v2 server pairs
    # with a per-boot password it prints at startup.
    opencode2_url: Optional[str] = None
    # ── Device pairing + access gate (F1 security) ──
    # Appended WITH defaults like every knob above: tests construct
    # Settings(**SETTINGS_KWARGS), so a required field would break every
    # existing construction.
    # State dir for pairing-pending.json / paired-devices.json (and later
    # audit.log). Coherent with DEFAULT_AUDIO_DIR's root.
    state_dir: Path = Path(DEFAULT_STATE_DIR).expanduser()
    # Access gate (access.py). All default to "off/empty", which keeps
    # the fail-closed Host allowlist on its L5 default set: loopback
    # forms + *.ts.net + these entries.
    allowed_hosts: tuple = ()
    allowed_origins: tuple = ()
    allow_any_host: bool = False
    # Tailscale identity under `tailscale serve`: Tailscale-User-Login
    # must match when set; fail-closed on a missing header unless
    # trusted_user_optional.
    trusted_user: str = ""
    trusted_user_optional: bool = False
    # Reverse-proxy device header/allowlist (doc 01 §2): when set, a
    # write must carry an allowlisted value in the named header.
    device_header: str = ""
    device_allowlist: tuple = ()
    # Optional identity gateway. An enabled gateway requires a JWKS URL,
    # audience and explicit trusted proxy addresses; optional is for dev only.
    identity_header: str = ""
    identity_jwks_url: str = ""
    identity_audience: str = ""
    identity_issuer: str = ""
    identity_trusted_proxies: tuple = ()
    identity_optional: bool = False
    identity_leeway_s: int = 60
    identity_jwks_ttl_s: int = 600
    # ── Audit trail (F1 security) ──
    # HERDR_BRAIN_AUDIT_CONTENT: "preview" keeps a bounded single-line
    # preview of content fields in each audit line; "none" redacts every
    # content string to the constant ⟨redacted⟩ (the metadata allowlist
    # in audit.py survives). Appended WITH a default like every knob
    # above: tests construct Settings(**SETTINGS_KWARGS).
    audit_content: str = DEFAULT_AUDIT_CONTENT
    # ── Live engine STT (S4, D7/D12/D13) ──
    # Appended WITH a default like the knobs above. The live engine's
    # dedicated in-process model — a faster-whisper size name, a snapshot
    # dir, or an HF repo cache dir (resolved to its snapshot in stt.py);
    # loaded strictly from local files. See the DEFAULT_LIVE_STT_* block
    # for the never-download and degrade-once policy.
    live_stt_model: str = DEFAULT_LIVE_STT_MODEL
    live_stt_device: str = DEFAULT_LIVE_STT_DEVICE
    live_stt_compute: str = DEFAULT_LIVE_STT_COMPUTE
    live_stt_fallback_model: str = DEFAULT_LIVE_STT_FALLBACK_MODEL
    # ── Local semantic turn completion (PRD-05 FR-02 amended, D18) ──
    # Appended WITH defaults like every knob above. Default OFF; the model
    # path is runtime state and the detector is advisory only.
    smart_turn_model: str = DEFAULT_SMART_TURN_MODEL
    smart_turn_enabled: bool = DEFAULT_SMART_TURN_ENABLED
    smart_turn_threshold: float = DEFAULT_SMART_TURN_THRESHOLD

    def __post_init__(self):
        # Accept plain strings for path fields regardless of the caller.
        for field in ("tts_home", "tts_bin", "audio_dir", "state_dir"):
            value = getattr(self, field)
            if not isinstance(value, Path):
                object.__setattr__(self, field, Path(value).expanduser())


def _parse_brain_port(raw: str, source: str) -> int:
    try:
        port = int(raw.strip())
    except ValueError:
        raise ValueError(f"invalid {source} value {raw!r}: expected an integer port") from None
    if not 1 <= port <= 65535:
        raise ValueError(f"invalid {source} value {raw!r}: port must be 1-65535")
    return port


def _persisted_brain_port(environ: dict) -> Optional[int]:
    """Persisted port from ``<config>/herdr-brain/config.env`` (design
    Decision 4). Sourcable KEY=VALUE lines: comments, quotes and unrelated
    keys are tolerated; a missing file or key means "not persisted"."""
    config_home = environ.get("XDG_CONFIG_HOME", "").strip()
    if config_home:
        base = Path(config_home).expanduser()
    else:
        home = environ.get("HOME", "").strip()
        if not home:
            return None
        base = Path(home).expanduser() / ".config"
    path = base / "herdr-brain" / "config.env"
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        if stripped.startswith("HERDR_BRAIN_PORT="):
            raw = stripped[len("HERDR_BRAIN_PORT="):].strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                raw = raw[1:-1]
            return _parse_brain_port(raw, str(path))
    return None


def _split_csv(raw: str) -> tuple:
    """Comma-separated env value -> tuple of non-empty stripped items."""
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def _flag(env: dict, name: str) -> bool:
    """Truthy spellings for boolean env toggles (1/true/yes)."""
    return str(env.get(name, "")).strip().lower() in ("1", "true", "yes")


def _parse_probability(raw: str, source: str) -> float:
    """A probability knob in [0, 1]; a typo fails loudly at load time."""
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            f"invalid {source} value {raw!r}: expected a number in [0, 1]"
        ) from None
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"invalid {source} value {raw!r}: expected 0-1")
    return value


def load_settings(env: Optional[dict] = None) -> Settings:
    """Builds Settings from ``env`` (defaults to ``os.environ``)."""
    environ = os.environ if env is None else env

    def getenv(name: str, default: str = "") -> str:
        return environ.get(name, default)

    def positive_int(name: str) -> int:
        """Positive int only (documented rule for the max-span knob):
        no "unlimited" spelling — 0/negative fail loudly at load."""
        value = int(getenv(name, str(DEFAULT_CONSULT_MAX_SPAN_DAYS)))
        if value < 1:
            raise ValueError(f"{name} must be a positive integer, got {value}")
        return value

    # AT-11 design Decision 4: HERDR_BRAIN_PORT -> persisted config.env ->
    # default 8741 (same order as the launcher resolver block and
    # tools/herdr_onboarding/resolve.py).
    raw_port = getenv("HERDR_BRAIN_PORT").strip()
    if raw_port:
        brain_port = _parse_brain_port(raw_port, "HERDR_BRAIN_PORT")
    else:
        brain_port = _persisted_brain_port(environ) or DEFAULT_BRAIN_PORT


    # Speech backend contract v1: HERDR_TTS_HOME names the herdr-tts repo
    # root; the surface CLI derives from it. An explicit HERDR_TTS_HOME
    # always wins; otherwise the default derives from the installation
    # location (sibling rule above) and an undeducible standalone install
    # fails loudly. The legacy HERDR_TTS_VENV / HERDR_TTS_PYTHON /
    # HERDR_TTS_ENGINE overrides are RETIRED (the brain no longer knows
    # about the venv or engine — surface only).
    explicit_tts_home = getenv("HERDR_TTS_HOME").strip()
    if explicit_tts_home:
        tts_home = Path(explicit_tts_home).expanduser()
    else:
        tts_home = _default_tts_home()

    # STT backend: fail loudly on unknown values — a typo must never
    # silently fall back to a different transcription engine.
    raw_backend = getenv("HERDR_BRAIN_STT_BACKEND", DEFAULT_STT_BACKEND).strip().lower()
    if raw_backend not in STT_BACKENDS:
        raise ValueError(
            f"invalid HERDR_BRAIN_STT_BACKEND value {raw_backend!r}: "
            f"expected one of {', '.join(STT_BACKENDS)}"
        )

    # Audit content mode: same loud-failure rule — a typo must never
    # silently switch redaction off (or on).
    raw_audit_content = getenv(
        "HERDR_BRAIN_AUDIT_CONTENT", DEFAULT_AUDIT_CONTENT
    ).strip().lower()
    if raw_audit_content not in AUDIT_CONTENTS:
        raise ValueError(
            f"invalid HERDR_BRAIN_AUDIT_CONTENT value {raw_audit_content!r}: "
            f"expected one of {', '.join(AUDIT_CONTENTS)}"
        )

    identity_header = getenv("HERDR_BRAIN_IDENTITY_HEADER").strip()
    identity_jwks_url = getenv("HERDR_BRAIN_IDENTITY_JWKS_URL").strip()
    identity_audience = getenv("HERDR_BRAIN_IDENTITY_AUDIENCE").strip()
    identity_trusted_proxies = _split_csv(getenv("HERDR_BRAIN_IDENTITY_TRUSTED_PROXIES"))
    if identity_header and not (identity_jwks_url and identity_audience and identity_trusted_proxies):
        raise ValueError("identity gate requires JWKS URL, audience and trusted proxies")
    if identity_header:
        parsed = urlsplit(identity_jwks_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("identity gate JWKS URL must be HTTPS without credentials")
        try:
            for entry in identity_trusted_proxies:
                ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValueError("identity gate trusted proxy must be an IP address or CIDR") from None
    identity_leeway_s = int(getenv("HERDR_BRAIN_IDENTITY_LEEWAY_S", "60"))
    identity_jwks_ttl_s = int(getenv("HERDR_BRAIN_IDENTITY_JWKS_TTL_S", "600"))
    if not 0 <= identity_leeway_s <= 300 or not 1 <= identity_jwks_ttl_s <= 86400:
        raise ValueError("invalid identity gate leeway or JWKS TTL")

    return Settings(
        herdr_bin=getenv("HERDR_BIN", "herdr"),
        glm_api_key=getenv("GLM_API_KEY") or None,
        glm_base_url=getenv("GLM_BASE_URL", DEFAULT_GLM_BASE_URL),
        glm_model=getenv("GLM_MODEL", DEFAULT_GLM_MODEL),
        tts_home=tts_home,
        tts_bin=tts_home / TTS_SURFACE_BIN,
        tts_voice=getenv("HERDR_BRAIN_VOICE", DEFAULT_TTS_VOICE),
        tts_rate=getenv("HERDR_BRAIN_RATE", DEFAULT_TTS_RATE),
        tts_timeout_s=int(getenv("HERDR_BRAIN_TTS_TIMEOUT_S", str(DEFAULT_TTS_TIMEOUT_S))),
        audio_dir=Path(getenv("HERDR_BRAIN_AUDIO_DIR", DEFAULT_AUDIO_DIR)).expanduser(),
        prompt_timeout_ms=int(getenv("HERDR_BRAIN_PROMPT_TIMEOUT_MS", str(DEFAULT_PROMPT_TIMEOUT_MS))),
        max_tool_rounds=int(getenv("HERDR_BRAIN_MAX_TOOL_ROUNDS", str(DEFAULT_MAX_TOOL_ROUNDS))),
        approval_timeout_s=int(getenv("HERDR_BRAIN_APPROVAL_TIMEOUT_S", str(DEFAULT_APPROVAL_TIMEOUT_S))),
        screen_lines=int(getenv("HERDR_BRAIN_SCREEN_LINES", str(DEFAULT_SCREEN_LINES))),
        stt_model=getenv("HERDR_BRAIN_STT_MODEL", DEFAULT_STT_MODEL),
        stt_device=getenv("HERDR_BRAIN_STT_DEVICE", DEFAULT_STT_DEVICE),
        stt_compute=getenv("HERDR_BRAIN_STT_COMPUTE", DEFAULT_STT_COMPUTE),
        stt_warmup=getenv("HERDR_BRAIN_STT_WARMUP", "1") not in ("0", "false", "no"),
        reader_timeout_s=int(getenv(
            "HERDR_BRAIN_READER_TIMEOUT_S", str(DEFAULT_READER_TIMEOUT_S)
        )),
        reader_concurrency=int(getenv(
            "HERDR_BRAIN_READER_CONCURRENCY", str(DEFAULT_READER_CONCURRENCY)
        )),
        announce_max_chars=int(getenv(
            "HERDR_BRAIN_ANNOUNCE_MAX_CHARS", str(DEFAULT_ANNOUNCE_MAX_CHARS)
        )),
        consult_budget_s=float(getenv(
            "HERDR_BRAIN_CONSULT_BUDGET_S", str(DEFAULT_CONSULT_BUDGET_S)
        )),
        cachewarn_ttl_s=float(getenv(
            "HERDR_BRAIN_CACHEWARN_TTL_S", str(DEFAULT_CACHEWARN_TTL_S)
        )),
        consult_narrow_items=int(getenv(
            "HERDR_BRAIN_CONSULT_NARROW_ITEMS", str(DEFAULT_CONSULT_NARROW_ITEMS)
        )),
        consult_narrow_chars=int(getenv(
            "HERDR_BRAIN_CONSULT_NARROW_CHARS", str(DEFAULT_CONSULT_NARROW_CHARS)
        )),
        consult_max_span_days=positive_int("HERDR_BRAIN_CONSULT_MAX_SPAN_DAYS"),
        report_db=getenv("HERDR_BRAIN_REPORT_DB") or None,
        followup_db=getenv("HERDR_BRAIN_FOLLOWUP_DB") or None,
        opencode_db=getenv("HERDR_BRAIN_OPENCODE_DB") or None,
        claude_root=getenv("HERDR_BRAIN_CLAUDE_ROOT") or None,
        antigravity_root=getenv("HERDR_BRAIN_ANTIGRAVITY_ROOT") or None,
        engram_db=getenv("HERDR_BRAIN_ENGRAM_DB") or None,
        brain_port=brain_port,
        stt_backend=raw_backend,
        whisper_ws_url=getenv("HERDR_BRAIN_WHISPER_WS_URL", DEFAULT_WHISPER_WS_URL),
        whisper_health_url=getenv("HERDR_BRAIN_WHISPER_HEALTH_URL", DEFAULT_WHISPER_HEALTH_URL),
        crew_port=_parse_brain_port(
            getenv("HERDR_BRAIN_CREW_PORT", str(DEFAULT_CREW_PORT)),
            "HERDR_BRAIN_CREW_PORT",
        ),
        crew_host=getenv("HERDR_BRAIN_CREW_HOST", DEFAULT_CREW_HOST).strip()
        or DEFAULT_CREW_HOST,
        opencode_url=getenv("HERDR_BRAIN_OPENCODE_URL", DEFAULT_OPENCODE_URL),
        opencode2_url=getenv("HERDR_BRAIN_OPENCODE2_URL").strip() or None,
        approval_token=getenv("HERDR_BRAIN_APPROVAL_TOKEN").strip(),
        # ── Device pairing + access gate (F1 security) ──
        state_dir=Path(getenv("HERDR_BRAIN_STATE_DIR", DEFAULT_STATE_DIR)).expanduser(),
        allowed_hosts=_split_csv(getenv("HERDR_BRAIN_ALLOWED_HOSTS")),
        allowed_origins=_split_csv(getenv("HERDR_BRAIN_ALLOWED_ORIGINS")),
        allow_any_host=_flag(environ, "HERDR_BRAIN_ALLOW_ANY_HOST"),
        trusted_user=getenv("HERDR_BRAIN_TRUSTED_USER").strip(),
        trusted_user_optional=_flag(environ, "HERDR_BRAIN_TRUSTED_USER_OPTIONAL"),
        device_header=getenv("HERDR_BRAIN_DEVICE_HEADER").strip(),
        device_allowlist=_split_csv(getenv("HERDR_BRAIN_DEVICE_ALLOWLIST")),
        identity_header=identity_header,
        identity_jwks_url=identity_jwks_url,
        identity_audience=identity_audience,
        identity_issuer=getenv("HERDR_BRAIN_IDENTITY_ISSUER").strip(),
        identity_trusted_proxies=identity_trusted_proxies,
        identity_optional=_flag(environ, "HERDR_BRAIN_IDENTITY_OPTIONAL"),
        identity_leeway_s=identity_leeway_s,
        identity_jwks_ttl_s=identity_jwks_ttl_s,
        audit_content=raw_audit_content,
        # ── Live engine STT (S4) ──
        live_stt_model=getenv("HERDR_BRAIN_LIVE_STT_MODEL", DEFAULT_LIVE_STT_MODEL),
        live_stt_device=getenv("HERDR_BRAIN_LIVE_STT_DEVICE", DEFAULT_LIVE_STT_DEVICE),
        live_stt_compute=getenv("HERDR_BRAIN_LIVE_STT_COMPUTE", DEFAULT_LIVE_STT_COMPUTE),
        live_stt_fallback_model=getenv(
            "HERDR_BRAIN_LIVE_STT_FALLBACK_MODEL", DEFAULT_LIVE_STT_FALLBACK_MODEL
        ),
        # ── Local semantic turn completion (PRD-05 FR-02 amended, D18) ──
        smart_turn_model=getenv(
            "HERDR_BRAIN_SMART_TURN_MODEL", DEFAULT_SMART_TURN_MODEL
        ),
        smart_turn_enabled=_flag(environ, "HERDR_BRAIN_SMART_TURN_ENABLED"),
        smart_turn_threshold=_parse_probability(
            getenv(
                "HERDR_BRAIN_SMART_TURN_THRESHOLD",
                str(DEFAULT_SMART_TURN_THRESHOLD),
            ),
            "HERDR_BRAIN_SMART_TURN_THRESHOLD",
        ),
    )
