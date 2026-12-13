"""Operations CLI (S8, doc 11 fase 2 + S3 config check; PN-16 cutover):

    herdr-brain serve [--root|--https=PORT] [--serve-status FILE|-]
    herdr-brain unserve [--root] [--serve-status FILE|-]
    herdr-brain qr [--serve-status FILE|-]
    herdr-brain logs [-n N] [-f]
    herdr-brain audit tail [--action X] [--device Y] [-n N]
    herdr-brain config check
    herdr-brain doctor [--serve-status FILE|-]

The terminal half of the cutover. One hard rule shapes ``serve`` and
``unserve``: the brain NEVER runs tailscale (L4) — the verbs PRINT the
exact commands for the operator to run, with an honest warning when
the recorded ``tailscale serve status --json`` shows another service
on the HTTPS root. ``serve`` also records what it published in
``<state_dir>/front-door.json`` (0600, non-secret facts only), and
``unserve`` compares the live mapping against that record and refuses
to retire a mapping it did not publish. ``qr`` prints the PWA URL
and, under it, a QR code of exactly that URL — encoded by the standard
library alone (``ops_qr``) and drawn with half-height blocks, forced
black on white on a terminal. Exit contract mirrors the other CLIs:
0 did the job, 1 failure, 2 usage.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path
from typing import IO, Callable, Optional, Sequence
from urllib.parse import quote, urlencode, urlsplit

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2

DEFAULT_TAIL_LINES = 20

# POST-05: the headless SDK client. One device credential (a paired
# bearer like the PWA's), held in a 0600 file under the state dir —
# never argv, never logs, never stdout.
SDK_TOKEN_FILE = "sdk-device-token"
SDK_DEFAULT_TIMEOUT_S = 30
# POST-05: a conversational `ask` turn runs LLM+tools and can
# legitimately exceed the fast-verb budget, so it carries its own,
# wider default. `--timeout` overrides per request, bounded below.
SDK_ASK_DEFAULT_TIMEOUT_S = 120
SDK_MAX_TIMEOUT_S = 600

SDK_USAGE = """usage: herdr-brain sdk <verb> [args]

  pair CODE [--label L] [--url URL] [--timeout S]
                      spend a pairing code against POST /pair and store
                      the device bearer 0600 in <state_dir>/sdk-device-token
                      (the token is never printed)
  herd [--url URL] [--timeout S]
                      the whole herd as JSON (GET /sdk/v1/herd)
  view [PANE_ID] [--modal] [--url URL] [--timeout S]
                      one pane's view (GET /sdk/v1/view)
  ask TEXT [--pane ID] [--session ID] [--reset] [--url URL] [--timeout S]
                      one conversational turn (POST /sdk/v1/ask)
  approval-current [--url URL] [--timeout S]
                      the live gate or {"approval": null}
  approval-action GATE_ID {approve|reject} [--url URL] [--timeout S]
                      resolve a gate (POST /sdk/v1/approval/{id}/action)

The client talks to the pinned /sdk/v1 surface — same handlers, auth
and audit as the PWA's HTTP routes. Base URL: --url, HERDR_BRAIN_SDK_URL,
or http://127.0.0.1:<HERDR_BRAIN_PORT|8741>. Bearer: HERDR_BRAIN_SDK_TOKEN
or the file `sdk pair` wrote. --timeout S caps one request in seconds
(finite, in (0, 600]; default 30, 120 for `ask`, whose conversational
turns run LLM+tools and can legitimately take longer). Exit: 0 ok,
1 failure, 2 usage."""

USAGE = """usage: herdr-brain <verb> [args]

  serve [--root|--https=PORT] [--serve-status FILE|-]
                     PRINT the tailscale serve command for the brain
                     (8443 by default; --root prints the post-cutover
                     root 443 form) with a warning when the recorded
                     status shows another service on 443, and record
                     the published mapping in <state_dir>/front-door.json
                     (0600: target, ports, URL, timestamp, command)
  unserve [--root] [--serve-status FILE|-]
                     PRINT the tailscale serve unset command; with the
                     recorded status it compares the live mapping with
                     the front-door record and refuses to retire a
                     mapping the brain did not publish
  qr                print the PWA's public URL and a scannable QR of it
   logs [-n N] [-f]  tail the daemon log (default 20 lines; -f follows)
   audit tail [--action X] [--device Y] [-n N]
                     tail the audit trail (default 20 lines), masked and
                     filtered by exact action and device label
  config check      per-file report of the operator TOML surfaces
   doctor [--serve-status FILE|-]
                       brain-side health rows (ports, root 443, the
                       cutover URLs approval-url/web-url, VAPID,
                       push store, crew roster, operator config)
  sdk <verb>          headless client for the pinned /sdk/v1 surface
                      (pair, herd, view, ask, approval-current,
                      approval-action) — see `herdr-brain sdk` alone
  skills <verb>       sync local skills to configured AI harnesses
                      (sync [--dry-run] [--target NAME] [--force], status)

The brain never executes tailscale itself: serve/unserve print the
exact commands for the operator to run."""


def _print(text: str, stream: Optional[IO] = None) -> None:
    print(text, file=stream if stream is not None else sys.stdout)


def _env_dict(env: Optional[dict]) -> dict:
    return dict(os.environ if env is None else env)


def _brain_port(environ: dict) -> str:
    return str(environ.get("HERDR_BRAIN_PORT", "") or "8741").strip()


def _state_dir(environ: dict) -> Path:
    from .config import load_settings

    override = str(environ.get("HERDR_BRAIN_STATE_DIR", "") or "").strip()
    if override:
        return Path(override)
    return Path(load_settings(environ).state_dir)


def _tailscale_serve_url(environ: dict, status_text: Optional[str] = None) -> str:
    """Discovers the public/tailnet URL pointing to this brain's port in tailscale serve."""
    port = _brain_port(environ)
    target = f"http://127.0.0.1:{port}"
    raw = status_text
    if raw is None:
        try:
            import subprocess

            proc = subprocess.run(
                ["tailscale", "serve", "status", "--json"],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0:
                raw = proc.stdout
        except (OSError, subprocess.SubprocessError):
            pass
    if not raw or not raw.strip():
        return ""
    try:
        import json

        data = json.loads(raw)
        web = data.get("Web", {})
        candidates = []
        for host_port, config in web.items():
            handlers = config.get("Handlers", {})
            for path, handler in handlers.items():
                if handler.get("Proxy") == target:
                    host, _, p = host_port.partition(":")
                    p_num = int(p) if p.isdigit() else 443
                    url = f"https://{host}" if p_num == 443 else f"https://{host}:{p_num}"
                    candidates.append((0 if p_num == 443 else 1, url))
        if candidates:
            candidates.sort(key=lambda c: c[0])
            return candidates[0][1]
    except (ValueError, TypeError, AttributeError):
        pass
    return ""


def _remote_url(
    environ: dict,
    serve_status: Optional[str] = None,
    probe_tailscale: bool = True,
) -> str:
    direct = str(environ.get("HERDR_BRAIN_REMOTE_URL", "") or "").strip()
    if direct:
        return direct
    # The persisted config.env carries the operator-declared remote URL
    # (the launcher's remote_url resolver, mirrored here read-only).
    config_home = environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(config_home).expanduser() if config_home else (
        Path(environ.get("HOME", "")).expanduser() / ".config"
        if str(environ.get("HOME", "")).strip() else None
    )
    if base is not None:
        path = base / "herdr-brain" / "config.env"
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                stripped = line.split("#", 1)[0].strip()
                if stripped.startswith("HERDR_BRAIN_REMOTE_URL="):
                    raw = stripped[len("HERDR_BRAIN_REMOTE_URL="):].strip()
                    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                        raw = raw[1:-1]
                    if raw:
                        return raw
        except OSError:
            pass
    if serve_status is None and not probe_tailscale:
        # Callers that must never reach for the tailscale binary (the
        # front-door record, PN-16 S2) stop here: env and config.env
        # only. A RECORDED status text is fine — parsing it runs
        # nothing.
        return ""
    return _tailscale_serve_url(environ, serve_status)


def _read_serve_status(value: str) -> Optional[str]:
    """The recorded ``tailscale serve status --json``: a file path, or
    ``-`` for stdin. The operator ran tailscale — this process did
    not."""
    if value == "-":
        return sys.stdin.read()
    try:
        return Path(value).read_text(encoding="utf-8")
    except OSError as exc:
        _print(f"error: cannot read the serve status file: {exc}", sys.stderr)
        return None


# ── verbs ───────────────────────────────────────────────────────────────────


def cmd_serve(args, environ: dict) -> int:
    port = _brain_port(environ)
    root = getattr(args, "root", False)
    https_port = getattr(args, "https", None)
    if root and https_port:
        _print("error: --root and --https are mutually exclusive", sys.stderr)
        return EXIT_USAGE
    command = (
        f"tailscale serve --bg http://127.0.0.1:{port}"
        if root
        else f"tailscale serve --bg --https={https_port or 8443} "
             f"http://127.0.0.1:{port}"
    )
    _print("[herdr-brain] The brain never runs tailscale — run this yourself:")
    _print(f"  {command}")
    status_value = getattr(args, "serve_status", None)
    status_text = None
    if status_value:
        status_text = _read_serve_status(status_value)
        if status_text is None:
            return EXIT_FAIL
        from .doctor import check_root_443

        row = check_root_443(status_text, int(port) if port.isdigit() else 8741)
        _print(f"  root 443: {row.detail}")
        if row.hint:
            _print(f"  fix: {row.hint}")
    else:
        _print(
            "  verify first with: tailscale serve status --json "
            "(pass it via --serve-status FILE|- for the root-443 hint)"
        )
    _print(
        "  then point the phone at the URL it prints (and `herdr-brain qr` "
        "shows it)."
    )
    # PN-16 S2: record what was published — non-secret facts only, so
    # `unserve` can prove ownership later. Never a tailscale lookup
    # here; the URL resolves from env/config or the recorded status.
    from . import front_door

    url = _remote_url(environ, status_text, probe_tailscale=False)
    entry = {
        "version": front_door.RECORD_VERSION,
        "target": f"http://127.0.0.1:{port}",
        "target_port": int(port) if port.isdigit() else None,
        "port": 443 if root else (https_port or 8443),
        "root": bool(root),
        "url": url,
        "ts": front_door.timestamp(),
        "command": command,
    }
    try:
        record = front_door.save(_state_dir(environ), entry)
        _print(f"  recorded in {record} (0600) — `unserve` compares it "
               "against the live mapping")
    except OSError as exc:
        _print(f"  warning: could not record the front-door state: {exc}",
               sys.stderr)
    return EXIT_OK


def cmd_unserve(args, environ: dict) -> int:
    root = getattr(args, "root", False)
    https_port = getattr(args, "https", None) or 8443
    port = 443 if root else https_port
    command = f"tailscale serve --https={port} off"

    def today_output() -> None:
        _print("[herdr-brain] The brain never runs tailscale — run this yourself:")
        _print(f"  {command}")
        if root:
            _print("  (this unsets only the root HTTPS 443 mapping for the brain)")
        else:
            _print("  (adjust the port if you published a different one)")

    status_value = getattr(args, "serve_status", None)
    if not status_value:
        # PN-16 S3: today's output plus the plain ownership statement —
        # without a live mapping to compare against, nothing proves the
        # mapping is ours.
        today_output()
        _print("  note: ownership cannot be proven (no --serve-status to compare)")
        return EXIT_OK
    text = _read_serve_status(status_value)
    if text is None:
        return EXIT_FAIL
    from . import front_door

    record = front_door.load(_state_dir(environ))
    record_target = str((record or {}).get("target") or "").strip()
    if not record_target:
        today_output()
        _print(
            "  note: ownership cannot be proven (no front-door.json record "
            "— run `herdr-brain serve` first)"
        )
        return EXIT_OK
    if not front_door.status_parses(text):
        # Fail closed (PN-16 correction): an unreadable status proves
        # nothing — the off command is never printed on a maybe.
        _print(
            "error: could not read the recorded `tailscale serve status "
            "--json` — ownership cannot be proven",
            sys.stderr,
        )
        _print(
            "  re-run it yourself and pass the file via --serve-status FILE|-",
            sys.stderr,
        )
        return EXIT_FAIL
    live = front_door.live_mapping_targets(text, port)
    foreign = sorted(live - {record_target})
    if foreign:
        # PN-16 S3: the live mapping points somewhere else — retiring it
        # would take down another service, so the off command is never
        # even printed.
        _print(
            f"error: the live mapping on port {port} points at "
            f"{', '.join(foreign)} — not what `serve` recorded "
            f"({record_target}); refusing to retire it",
            sys.stderr,
        )
        return EXIT_FAIL
    if live:
        today_output()
        _print(f"  ownership verified: the live mapping matches the "
               f"front-door.json record ({record_target})")
        return EXIT_OK
    if front_door.port_entry_exists(text, port):
        # Fail closed: an entry names this port but its target cannot
        # be read in this status shape — a mapping may exist, so the
        # off command must not look verified or safe.
        _print(
            f"error: a mapping exists on port {port} but its target cannot "
            f"be read in this recorded status shape — ownership cannot be "
            f"proven (front-door.json records {record_target})",
            sys.stderr,
        )
        _print(
            "  re-run `tailscale serve status --json` yourself and pass "
            "the file via --serve-status FILE|-; run the off command "
            "yourself only if you really mean it",
            sys.stderr,
        )
        return EXIT_FAIL
    today_output()
    _print(f"  note: no live mapping on port {port} in the recorded "
           "status (already off?)")
    return EXIT_OK


def _print_qr(url: str) -> int:
    """The URL as a terminal QR: half-height blocks, forced black on white
    when stdout is a terminal (a dark theme would invert plain blocks).
    The QR carries the URL and nothing else."""
    from .ops_qr import encode_matrix, render_terminal

    try:
        qr = render_terminal(encode_matrix(url), colors=sys.stdout.isatty())
    except ValueError as exc:  # the encoder's one refusal: no symbol holds it
        _print(f"error: {exc} — copy the URL instead", sys.stderr)
        return EXIT_FAIL
    _print(qr)
    return EXIT_OK


def cmd_qr(args, environ: dict) -> int:
    status_value = getattr(args, "serve_status", None)
    serve_status = None
    if status_value:
        serve_status = _read_serve_status(status_value)
    url = _remote_url(environ, serve_status)
    if not url:
        _print(
            "no remote URL is configured — set HERDR_BRAIN_REMOTE_URL, "
            "persist it in config.env, or publish with `herdr-brain serve`",
            sys.stderr,
        )
        return EXIT_FAIL
    _print(f"PWA URL: {url}")
    return _print_qr(url)


def follow_tail(path: Path, n: int, sleep: Callable[[float], None]) -> None:
    """Prints appended lines as they land, until interrupted."""
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        # Skip to the tail start, then stream.
        handle.seek(0, os.SEEK_END)
        try:
            while True:
                line = handle.readline()
                if line:
                    _print(line.rstrip("\n"))
                    continue
                sleep(0.5)
        except KeyboardInterrupt:
            return


def cmd_logs(args, environ: dict, _sleep: Optional[Callable] = None) -> int:
    from .audit_reader import tail_lines

    log_path = _state_dir(environ) / "server.log"
    if not log_path.is_file():
        _print(
            f"error: no daemon log at {log_path} — is the brain running "
            "(`herdr-brain status`)?",
            sys.stderr,
        )
        return EXIT_FAIL
    count = getattr(args, "n", None) or DEFAULT_TAIL_LINES
    for line in tail_lines(log_path, count):
        _print(line)
    if getattr(args, "f", False):
        follow_tail(log_path, count, _sleep or time.sleep)
    return EXIT_OK


def cmd_audit(args, environ: dict) -> int:
    """`audit tail` (PN-02 S3): the trail is now readable. The reader
    masks every line on the way out — lines persisted before the trail
    learned to mask are the reason — and never touches the file: no
    permission change, no copy, no rewrite."""
    from .audit_reader import DEFAULT_TAIL, tail

    if (getattr(args, "audit_verb", None) or "") != "tail":
        _print(
            "usage: herdr-brain audit tail [--action X] [--device Y] [-n N]",
            sys.stderr,
        )
        return EXIT_USAGE
    path = _state_dir(environ) / "audit.log"
    if not path.is_file():
        _print(
            f"error: no audit trail at {path} — nothing was audited yet "
            "(`herdr-brain pair` mints the first line)",
            sys.stderr,
        )
        return EXIT_FAIL
    count = getattr(args, "n", None) or DEFAULT_TAIL
    for line in tail(
        path, count, action=getattr(args, "action", None),
        device=getattr(args, "device", None),
    ):
        _print(line)
    return EXIT_OK


def cmd_config(args, environ: dict) -> int:
    if (args.sub or "") != "check":
        _print("usage: herdr-brain config check", sys.stderr)
        return EXIT_USAGE
    from .operator_config import OperatorConfig

    catalog = OperatorConfig()
    any_issue = False
    for file_report in catalog.check():
        if not file_report.present:
            _print(f"{file_report.file}: absent (the {file_report.surface} "
                   "surface is empty)")
            continue
        status = "ok" if not file_report.issues else "ISSUES"
        _print(
            f"{file_report.file}: present, {file_report.row_count} row(s), {status}"
        )
        for issue in file_report.issues:
            any_issue = True
            _print(f"  {issue.describe()}")
    return EXIT_FAIL if any_issue else EXIT_OK


def _plugin_config_path(environ: dict) -> Optional[Path]:
    """The tts-plugin's managed settings file (read-only use): the
    plugin's own HERDR_TTS_CONFIG_FILE override, else
    ``~/.config/herdr-tts/config.env``. ``None`` when no home is
    discoverable."""
    override = str(environ.get("HERDR_TTS_CONFIG_FILE", "") or "").strip()
    if override:
        return Path(override)
    config_home = str(environ.get("XDG_CONFIG_HOME", "") or "").strip()
    base = Path(config_home).expanduser() if config_home else (
        Path(environ.get("HOME", "")).expanduser() / ".config"
        if str(environ.get("HOME", "")).strip() else None
    )
    if base is None:
        return None
    return base / "herdr-tts" / "config.env"


def cmd_doctor(args, environ: dict) -> int:
    from . import doctor

    state = _state_dir(environ)
    port = _brain_port(environ)
    crew_port = str(environ.get("HERDR_BRAIN_CREW_PORT", "") or "8747").strip()
    status_value = getattr(args, "serve_status", None)
    serve_status = None
    if status_value:
        serve_status = _read_serve_status(status_value)
        if serve_status is None:
            return EXIT_FAIL
    # PN-16 S4: the cutover rows read the plugin's two public URLs.
    # The env carries the plugin's own precedence (env > config.env).
    plugin_path = _plugin_config_path(environ)
    plugin_values = None
    if plugin_path is not None:
        plugin_values = doctor.read_plugin_config(plugin_path)
        for key in doctor.PLUGIN_CONFIG_KEYS:
            env_value = str(environ.get(key, "") or "").strip()
            if env_value:
                plugin_values[key] = env_value
    rows = doctor.run_all(
        state,
        int(port) if port.isdigit() else 8741,
        int(crew_port) if crew_port.isdigit() else 8747,
        serve_status_text=serve_status,
        plugin_values=plugin_values,
        brain_url=_remote_url(environ, serve_status),
    )
    return doctor.report(rows)


# ── the sdk client (POST-05) ────────────────────────────────────────────────


def _sdk_url(args, environ: dict) -> str:
    """Base URL precedence: --url, HERDR_BRAIN_SDK_URL, then loopback on
    the brain's own port (the same default `herdr-brain status` uses)."""
    explicit = getattr(args, "url", None)
    if explicit:
        return explicit.rstrip("/")
    direct = str(environ.get("HERDR_BRAIN_SDK_URL", "") or "").strip()
    if direct:
        return direct.rstrip("/")
    return f"http://127.0.0.1:{_brain_port(environ)}"


def _sdk_token_path(environ: dict) -> Path:
    return _state_dir(environ) / SDK_TOKEN_FILE


def _read_sdk_token(environ: dict) -> Optional[str]:
    """The device bearer: the env override first, then the 0600 file
    `sdk pair` wrote. Neither is ever echoed anywhere."""
    env_token = str(environ.get("HERDR_BRAIN_SDK_TOKEN", "") or "").strip()
    if env_token:
        return env_token
    try:
        token = _sdk_token_path(environ).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token or None


def _store_sdk_token(environ: dict, token: str) -> Path:
    """Persist the pair credential ATOMICALLY and owner-only, following
    pairing.py's discipline: a unique sibling temp (O_EXCL, 0600) plus
    os.replace. A pre-existing file never keeps looser bits for even
    one instant (no O_TRUNC on the target, no window before a chmod),
    readers never see a half-written credential, and the replace never
    follows a symlink left in the token's place."""
    import secrets

    from .pairing import ensure_private_dir

    path = _sdk_token_path(environ)
    ensure_private_dir(path.parent)
    tmp = path.with_name(
        f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    )
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise
    # Belt and suspenders: the temp was born 0600 and replace carries
    # the inode, but an exotic filesystem must not silently widen it.
    os.chmod(path, 0o600)
    return path


def _sdk_base_url_error(base_url: str) -> Optional[str]:
    """Fail-closed base URL validation: the client never turns a bad
    base into a request. ``file://`` (SSRF-shaped), host-less and
    control-character URLs are refused before any credential or
    connection exists — a clean stderr line, never a traceback."""
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in base_url):
        return "base URL contains control characters"
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        return "malformed base URL"
    if parsed.scheme not in ("http", "https"):
        return (
            f"unsupported scheme {parsed.scheme or '(none)'} in base URL "
            f"{base_url!r} — use http or https"
        )
    if not parsed.netloc:
        return f"base URL {base_url!r} needs a host"
    return None


def _sdk_origin(base_url: str) -> str:
    """The strict ``scheme://netloc`` Origin the doc-01 same-origin rule
    compares against — a base URL carrying a subpath must not leak it
    into the Origin header."""
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        return base_url
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc else base_url


def _sdk_request_object(
    method: str,
    base_url: str,
    path: str,
    *,
    token: Optional[str] = None,
    body: Optional[dict] = None,
):
    """The pure request builder every sdk verb goes through. Every
    state-changing method mirrors the base URL's scheme://netloc as its
    Origin — exactly the header the PWA itself sends, so the doc-01
    same-origin write rule passes without any matrix relaxation
    (loopback needs no Origin; mirroring is honest there too)."""
    import urllib.request

    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if method not in ("GET", "HEAD"):
        headers["Origin"] = _sdk_origin(base_url)
    return urllib.request.Request(
        f"{base_url}{path}", data=data, headers=headers, method=method
    )


def _sdk_http_request(
    method: str,
    base_url: str,
    path: str,
    *,
    token: Optional[str] = None,
    body: Optional[dict] = None,
    timeout: float = SDK_DEFAULT_TIMEOUT_S,
) -> tuple:
    """The I/O seam of the sdk client (tests stub this): one request in,
    a ``(status, body bytes)`` tuple out. Transport errors (OSError and
    urllib's URLError) propagate — the verb handlers turn them into the
    exit-1 path."""
    import urllib.error
    import urllib.request

    request = _sdk_request_object(
        method, base_url, path, token=token, body=body
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        finally:
            exc.close()
        return exc.code, body


def _sdk_query(params: dict) -> str:
    live = {k: v for k, v in params.items() if v is not None}
    return f"?{urlencode(live)}" if live else ""


def _sdk_timeout(args, default: float) -> tuple:
    """Resolve the request timeout for an sdk verb: ``default`` when
    --timeout is absent, else the given seconds — a finite positive
    number capped at SDK_MAX_TIMEOUT_S. Returns ``(seconds, None)`` or
    ``(None, error)``; the error is an EXIT_USAGE message."""
    raw = getattr(args, "timeout", None)
    if raw is None:
        return default, None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = None
    if (
        value is None
        or not math.isfinite(value)
        or value <= 0
        or value > SDK_MAX_TIMEOUT_S
    ):
        return None, (
            f"error: --timeout must be a finite number of seconds in "
            f"(0, {SDK_MAX_TIMEOUT_S}] (got {raw!r})"
        )
    return value, None


def _sdk_call(args, environ: dict, method: str, path: str,
              body: Optional[dict] = None,
              default_timeout: float = SDK_DEFAULT_TIMEOUT_S) -> int:
    """Shared client path: resolve and VALIDATE the base URL, resolve
    the credential, one request, verbatim JSON to stdout on success,
    `error: HTTP <status>: <detail>` on stderr with exit 1 otherwise."""
    timeout, timeout_error = _sdk_timeout(args, default_timeout)
    if timeout_error is not None:
        _print(timeout_error, sys.stderr)
        return EXIT_USAGE
    base_url = _sdk_url(args, environ)
    url_error = _sdk_base_url_error(base_url)
    if url_error is not None:
        _print(f"error: {url_error}", sys.stderr)
        return EXIT_FAIL
    token = _read_sdk_token(environ)
    if token is None:
        _print(
            "error: no sdk device credential — run `herdr-brain sdk pair "
            "<code>` first (or set HERDR_BRAIN_SDK_TOKEN)",
            sys.stderr,
        )
        return EXIT_FAIL
    try:
        status, payload = _sdk_http_request(
            method, base_url, path, token=token, body=body, timeout=timeout
        )
    except OSError as exc:
        _print(f"error: cannot reach the brain at {base_url}: {exc}",
               sys.stderr)
        return EXIT_FAIL
    except ValueError as exc:
        _print(f"error: sdk request failed: {exc}", sys.stderr)
        return EXIT_FAIL
    if status >= 400:
        _print(
            f"error: HTTP {status}: "
            f"{payload.decode('utf-8', 'replace').strip()}",
            sys.stderr,
        )
        return EXIT_FAIL
    text = payload.decode("utf-8", "replace")
    _print(text)
    return EXIT_OK


def _sdk_verb_pair(args, environ: dict) -> int:
    timeout, timeout_error = _sdk_timeout(args, SDK_DEFAULT_TIMEOUT_S)
    if timeout_error is not None:
        _print(timeout_error, sys.stderr)
        return EXIT_USAGE
    base_url = _sdk_url(args, environ)
    url_error = _sdk_base_url_error(base_url)
    if url_error is not None:
        _print(f"error: {url_error}", sys.stderr)
        return EXIT_FAIL
    body = {"code": args.code, "label": args.label or "sdk-cli"}
    try:
        status, payload = _sdk_http_request(
            "POST", base_url, "/pair", body=body, timeout=timeout
        )
    except OSError as exc:
        _print(f"error: cannot reach the brain at {base_url}: {exc}",
               sys.stderr)
        return EXIT_FAIL
    except ValueError as exc:
        _print(f"error: sdk request failed: {exc}", sys.stderr)
        return EXIT_FAIL
    if status >= 400:
        _print(
            f"error: HTTP {status}: "
            f"{payload.decode('utf-8', 'replace').strip()}",
            sys.stderr,
        )
        return EXIT_FAIL
    try:
        outcome = json.loads(payload.decode("utf-8"))
    except ValueError:
        outcome = None
    token = (outcome or {}).get("token")
    if not isinstance(token, str) or not token.strip():
        _print("error: /pair answer carried no usable token", sys.stderr)
        return EXIT_FAIL
    label = (outcome or {}).get("label") or body["label"]
    path = _store_sdk_token(environ, token)
    _print(f"sdk device paired: {label}")
    _print(f"  token stored in {path} (0600)")
    return EXIT_OK


def _sdk_verb_herd(args, environ: dict) -> int:
    return _sdk_call(args, environ, "GET", "/sdk/v1/herd")


def _sdk_verb_view(args, environ: dict) -> int:
    path = "/sdk/v1/view" + _sdk_query({
        "pane_id": getattr(args, "pane_id", None),
        "modal": 1 if getattr(args, "modal", False) else None,
    })
    return _sdk_call(args, environ, "GET", path)


def _sdk_verb_ask(args, environ: dict) -> int:
    body = {
        "text": args.text,
        "pane_id": getattr(args, "pane", None),
        "session_id": getattr(args, "session", None),
        "reset": bool(getattr(args, "reset", False)),
    }
    return _sdk_call(
        args, environ, "POST", "/sdk/v1/ask", body=body,
        default_timeout=SDK_ASK_DEFAULT_TIMEOUT_S,
    )


def _sdk_verb_approval_current(args, environ: dict) -> int:
    return _sdk_call(args, environ, "GET", "/sdk/v1/approval/current")


def _sdk_verb_approval_action(args, environ: dict) -> int:
    if args.decision not in ("approve", "reject"):
        _print(
            "usage: herdr-brain sdk approval-action GATE_ID {approve|reject}",
            sys.stderr,
        )
        return EXIT_USAGE
    # The gate id interpolates into a single path segment: one segment,
    # no separators, no traversal — a malformed id is a usage error,
    # and a valid-but-odd one is percent-quoted (route params decode it
    # back server-side).
    gate_id = args.gate_id.strip()
    if (
        not gate_id
        or "/" in gate_id
        or ".." in gate_id
        or any(ch.isspace() for ch in gate_id)
    ):
        _print(
            "error: gate_id must be a single path segment without slashes "
            "or whitespace",
            sys.stderr,
        )
        return EXIT_USAGE
    path = f"/sdk/v1/approval/{quote(gate_id, safe='')}/action"
    return _sdk_call(
        args, environ, "POST", path, body={"decision": args.decision}
    )


_SDK_VERBS = {
    "pair": _sdk_verb_pair,
    "herd": _sdk_verb_herd,
    "view": _sdk_verb_view,
    "ask": _sdk_verb_ask,
    "approval-current": _sdk_verb_approval_current,
    "approval-action": _sdk_verb_approval_action,
}


def cmd_sdk(args, environ: dict) -> int:
    verb = getattr(args, "sdk_verb", None)
    handler = _SDK_VERBS.get(verb)
    if handler is None:
        _print(SDK_USAGE, sys.stderr)
        return EXIT_USAGE
    return handler(args, environ)


def cmd_skills(args, environ: dict) -> int:
    from . import skills_sync

    verb = getattr(args, "skills_verb", None)
    if verb == "sync":
        try:
            rc, summary = skills_sync.run_sync(
                environ,
                _state_dir(environ),
                dry_run=bool(getattr(args, "dry_run", False)),
                targets_filter=getattr(args, "target", None),
                force=bool(getattr(args, "force", False)),
            )
        except skills_sync.SkillsSyncError as exc:
            _print(
                skills_sync._mask(f"error: {exc}", environ),
                sys.stderr,
            )
            return EXIT_FAIL
        _print(skills_sync.format_sync_report(summary, environ))
        return rc
    if verb == "status":
        try:
            summary = skills_sync.read_status(_state_dir(environ))
        except skills_sync.SkillsSyncError as exc:
            _print(
                skills_sync._mask(f"error: {exc}", environ),
                sys.stderr,
            )
            return EXIT_FAIL
        _print(skills_sync.format_status_report(summary, environ))
        return EXIT_OK
    _print(skills_sync.SKILLS_USAGE, sys.stderr)
    return EXIT_USAGE


# ── the parser ──────────────────────────────────────────────────────────────


def build_parser():
    import argparse

    parser = argparse.ArgumentParser(prog="herdr-brain", add_help=False)
    sub = parser.add_subparsers(dest="verb")
    serve = sub.add_parser("serve")
    serve.add_argument("--root", action="store_true")
    serve.add_argument("--https", type=int, default=None)
    serve.add_argument("--serve-status", default=None)
    unserve = sub.add_parser("unserve")
    unserve.add_argument("--root", action="store_true")
    unserve.add_argument("--https", type=int, default=None)
    unserve.add_argument("--serve-status", default=None)
    qr = sub.add_parser(
        "qr", help="print the PWA's public URL and a scannable QR of it"
    )
    qr.add_argument("--serve-status", default=None)
    logs = sub.add_parser("logs")
    logs.add_argument("-n", type=int, default=None)
    logs.add_argument("-f", action="store_true")
    audit_parser = sub.add_parser(
        "audit",
        help="read the audit trail: audit tail [--action X] [--device Y] [-n N]",
    )
    audit_sub = audit_parser.add_subparsers(dest="audit_verb")
    audit_tail = audit_sub.add_parser(
        "tail",
        help="the last N audited actions (default 20), masked, filtered "
        "by exact action and device label",
    )
    audit_tail.add_argument("--action", default=None, help="exact action name, e.g. device.revoke")
    audit_tail.add_argument("--device", default=None, help="exact device label, e.g. phone")
    audit_tail.add_argument("-n", type=int, default=None, help="how many lines (default 20)")
    config = sub.add_parser("config")
    config.add_argument("sub", nargs="?", default="")
    doc = sub.add_parser("doctor")
    doc.add_argument("--serve-status", default=None)
    sdk_parser = sub.add_parser("sdk")
    sdk_sub = sdk_parser.add_subparsers(dest="sdk_verb")
    sdk_pair = sdk_sub.add_parser("pair")
    sdk_pair.add_argument("code")
    sdk_pair.add_argument("--label", default=None)
    sdk_pair.add_argument("--url", default=None)
    sdk_pair.add_argument("--timeout", default=None)
    sdk_herd = sdk_sub.add_parser("herd")
    sdk_herd.add_argument("--url", default=None)
    sdk_herd.add_argument("--timeout", default=None)
    sdk_view = sdk_sub.add_parser("view")
    sdk_view.add_argument("pane_id", nargs="?", default=None)
    sdk_view.add_argument("--modal", action="store_true")
    sdk_view.add_argument("--url", default=None)
    sdk_view.add_argument("--timeout", default=None)
    sdk_ask = sdk_sub.add_parser("ask")
    sdk_ask.add_argument("text")
    sdk_ask.add_argument("--pane", default=None)
    sdk_ask.add_argument("--session", default=None)
    sdk_ask.add_argument("--reset", action="store_true")
    sdk_ask.add_argument("--url", default=None)
    sdk_ask.add_argument("--timeout", default=None)
    sdk_approval_current = sdk_sub.add_parser("approval-current")
    sdk_approval_current.add_argument("--url", default=None)
    sdk_approval_current.add_argument("--timeout", default=None)
    sdk_action = sdk_sub.add_parser("approval-action")
    sdk_action.add_argument("gate_id")
    sdk_action.add_argument("decision")
    sdk_action.add_argument("--url", default=None)
    sdk_action.add_argument("--timeout", default=None)
    skills_parser = sub.add_parser("skills")
    skills_sub = skills_parser.add_subparsers(dest="skills_verb")
    skills_sync_p = skills_sub.add_parser("sync")
    skills_sync_p.add_argument("--dry-run", action="store_true")
    skills_sync_p.add_argument("--target", action="append", default=None)
    skills_sync_p.add_argument("--force", action="store_true")
    skills_sub.add_parser("status")
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    env: Optional[dict] = None,
    _sleep: Optional[Callable[[float], None]] = None,
) -> int:
    args = build_parser().parse_args(
        list(sys.argv[1:] if argv is None else argv)
    )
    environ = _env_dict(env)
    verb = args.verb
    if verb == "serve":
        return cmd_serve(args, environ)
    if verb == "unserve":
        return cmd_unserve(args, environ)
    if verb == "qr":
        return cmd_qr(args, environ)
    if verb == "logs":
        return cmd_logs(args, environ, _sleep=_sleep)
    if verb == "audit":
        return cmd_audit(args, environ)
    if verb == "config":
        return cmd_config(args, environ)
    if verb == "doctor":
        return cmd_doctor(args, environ)
    if verb == "sdk":
        return cmd_sdk(args, environ)
    if verb == "skills":
        return cmd_skills(args, environ)
    _print(USAGE, sys.stderr)
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover - module entry
    sys.exit(main())
