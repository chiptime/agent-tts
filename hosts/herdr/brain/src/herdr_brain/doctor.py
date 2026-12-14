"""Operational doctor checks (S8, doc 11 fase 2): the brain-side rows.

Distinct from the onboarding doctor (``tools/herdr_onboarding/doctor.py``,
which probes the INSTALL): these rows are the running brain's own
surfaces —

* ``port-brain`` / ``port-crew`` — someone already listening on the
  brain's (or the crew listener's) port; a running brain answering its
  own ``/health`` on the PWA port is healthy, not a conflict;
* ``root-443`` — who owns the tailnet's HTTPS root, read from a
  RECORDED ``tailscale serve status --json`` the operator supplies;
  the brain never runs tailscale (L4), so the raw text comes in and the
  answer is generic: another service's target, this brain's target, or
  no mapping;
* ``approval-url`` / ``web-url`` — the two cutover URL rows (PN-16
  S4): whether the ntfy approval URL configured in the tts-plugin
  answers (one bounded ``/health`` GET), and whether the plugin's
  ``WEB_URL`` host is the brain's remote host as ``qr`` resolves it.
  Both read ``~/.config/herdr-tts/config.env`` read-only and are not
  failures when nothing is configured;
* ``vapid`` / ``push-store`` — Web Push keys present (value never
  printed) and the subscription store loadable;
* ``crew`` — the roster loads (solo is healthy; corrupt fails closed);
* ``operator-config`` — the four TOML surfaces load with no skipped
  rows.

Every check is read-only, no secret value ever reaches a detail string,
and each failure names its repair. ``report`` prints the table and
returns the process exit code (0 all ok, 1 any failed row).
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlsplit


@dataclass(frozen=True)
class CheckResult:
    """One doctor row: a verdict, what was observed, and the repair."""

    name: str
    ok: bool
    detail: str
    hint: str = ""


# ── port conflicts ──────────────────────────────────────────────────────────


def _default_port_probe(port: int) -> bool:
    """Whether something already ACCEPTS on this loopback port.

    One loopback connect with a tiny timeout: a listener answers
    (True), a free port refuses (False). Never binds, never holds a
    socket open, touches loopback only."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _default_self_probe(port: int) -> bool:
    """Whether the listener on this loopback port is a herdr-brain.

    One GET of ``/health`` with a tiny timeout; the brain answers
    ``{"status": "ok", "version", "stt", "tts"}``. Anything else (no
    answer, another shape, not JSON) is a foreign listener. The body is
    never reflected into a detail string."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.5) as resp:
            body = json.loads(resp.read(4096))
    except (OSError, ValueError):
        return False
    return (
        isinstance(body, dict)
        and body.get("status") == "ok"
        and all(key in body for key in ("version", "stt", "tts"))
    )


def check_ports(
    probe: Callable[[int], bool], brain_port: int, crew_port: int,
    is_self: Optional[Callable[[int], bool]] = None,
) -> list[CheckResult]:
    """The two ports this daemon wants: the PWA port always, the crew
    port whenever a crew exists (probing it is harmless either way —
    free simply means available). A busy PWA port is healthy when
    ``is_self`` recognises the listener as this brain."""
    rows = []
    if probe(brain_port) and is_self is not None and is_self(brain_port):
        rows.append(CheckResult(
            "port-brain", True, f"this brain is listening on 127.0.0.1:{brain_port}"
        ))
    elif probe(brain_port):
        rows.append(CheckResult(
            "port-brain", False,
            f"something is already listening on 127.0.0.1:{brain_port}",
            f"stop it, or set HERDR_BRAIN_PORT (persisted in config.env) "
            f"to a free port instead of {brain_port}",
        ))
    else:
        rows.append(CheckResult("port-brain", True, f"port {brain_port} is free"))
    if probe(crew_port):
        rows.append(CheckResult(
            "port-crew", False,
            f"something is already listening on 127.0.0.1:{crew_port} "
            "(the crew TLS listener wants it)",
            f"free {crew_port} or set HERDR_BRAIN_CREW_PORT",
        ))
    else:
        rows.append(CheckResult("port-crew", True, f"port {crew_port} is free"))
    return rows


# ── root 443 ownership, from a RECORDED status ──────────────────────────────


def _is_443_key(key) -> bool:
    """A port-443 key: the bare port (``"443"``/443) or the
    ``"<host>:443"`` form ``tailscale serve status --json`` uses under
    ``Web``."""
    return key == "443" or key == 443 or (isinstance(key, str) and key.endswith(":443"))


def _collect_443(node, found: list) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if _is_443_key(key):
                found.append(value)
            else:
                _collect_443(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_443(item, found)


def _walk_for_443(node) -> tuple[Optional[object], bool]:
    """Find the port-443 entry in the recorded status and return (its
    value, found). The tailscale status shape has moved across
    versions, so every 443 key is collected generically; the first one
    that names a proxy target wins (the real shape lists a bare
    ``TCP."443"`` with no target before ``Web."<host>:443"``)."""
    candidates: list = []
    _collect_443(node, candidates)
    if not candidates:
        return None, False
    for value in candidates:
        if _targets_text(value) != "an unnamed target":
            return value, True
    return candidates[0], True


def _targets_text(root_value) -> str:
    """A short generic rendering of what the 443 mapping points at —
    target URLs only, never interpreted."""
    texts: list[str] = []

    def _collect(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("Proxy", "proxy", "URL", "url") and isinstance(value, str):
                    texts.append(value)
                else:
                    _collect(value)
        elif isinstance(node, list):
            for item in node:
                _collect(item)

    _collect(root_value)
    return ", ".join(dict.fromkeys(texts)) or "an unnamed target"


def check_root_443(status_text: str, brain_port: int) -> CheckResult:
    """Who owns the tailnet's HTTPS root, from recorded status JSON.

    Informational by design (ok=True): the row's job is the WARNING the
    serve verb also prints — taking 443 while another service holds it
    is the operator's cutover decision, not a health failure."""
    hint = (
        "the cutover is manual: stop the other service and unserve its "
        "mapping before `herdr-brain serve --root`"
    )
    try:
        parsed = json.loads(status_text)
    except (ValueError, TypeError):
        return CheckResult(
            "root-443", True,
            "could not read the recorded `tailscale serve status --json`",
            "re-run `tailscale serve status --json` yourself and pass the file",
        )
    root_value, found = _walk_for_443(parsed)
    if not found:
        return CheckResult(
            "root-443", True, "no mapping on 443 in the recorded status",
            "the root is free; `herdr-brain serve --root` prints the command",
        )
    targets = _targets_text(root_value)
    if f":{brain_port}" in targets or f":{brain_port}/" in targets:
        return CheckResult(
            "root-443", True,
            f"the root 443 mapping already points at this brain ({targets})",
            "",
        )
    return CheckResult(
        "root-443", True,
        f"another service owns the HTTPS root port (the mapping points at "
        f"{targets})",
        hint,
    )


# ── Web Push: VAPID keys + the subscription store ───────────────────────────


def check_push(state_dir) -> list[CheckResult]:
    state_dir = Path(state_dir)
    rows: list[CheckResult] = []

    from .webpush.store import StoreError, SubscriptionStore
    from .webpush.vapid import VapidError, load_keys

    try:
        keys = load_keys(state_dir)
        if keys is None:
            # The service creates its own pair on first start; a missing
            # file only means it has not started here yet (doctor stays
            # read-only and never creates it).
            rows.append(CheckResult(
                "vapid", False, "no VAPID keys yet — the service creates them on first start",
                "start the brain service (`herdr-brain restart`); to reuse an "
                "existing pair instead, `herdr-brain push import <dotenv>`",
            ))
        else:
            rows.append(CheckResult(
                "vapid", True, "VAPID keys present (Web Push armed)",
            ))
            # The public key names the sender; still, the detail stays
            # keyless — nothing about the pair belongs in a report.
    except VapidError as exc:
        rows.append(CheckResult(
            "vapid", False, f"VAPID keys are configured but broken: {exc}",
            "repair or remove vapid.json, then `herdr-brain push import` a "
            "valid pair",
        ))

    try:
        store = SubscriptionStore(state_dir)
        count = len(store.list())
        rows.append(CheckResult(
            "push-store", True, f"push subscription store ok ({count} active)",
        ))
    except StoreError as exc:
        rows.append(CheckResult(
            "push-store", False,
            f"the push subscription store is corrupt: {exc}",
            "repair or remove push-subscriptions.json by hand — the brain "
            "refuses to reset it",
        ))
    return rows


# ── crew roster ─────────────────────────────────────────────────────────────


def check_crew(state_dir) -> CheckResult:
    from .crew.roster import CrewRoster, CrewRosterCorrupt

    state_dir = Path(state_dir)
    try:
        roster = CrewRoster.load(state_dir)
    except CrewRosterCorrupt as exc:
        return CheckResult(
            "crew", False, f"the crew roster is corrupt: {exc}",
            "inspect crew.json by hand — the brain refuses to reset it (a "
            "reset would un-pin every peer)",
        )
    if not roster.has_crew:
        return CheckResult("crew", True, "solo (no crew declared)")
    names = ", ".join(sorted(roster.peers)) or "no peers yet"
    detail = f"role {roster.role} as {roster.self_name or '?'}; peers: {names}"
    # PN-11b S4: the secret-rotation grace window is EXPLICIT where the
    # operator looks — whether one is open right now, and until when.
    # Additive only: a solo / no-crew row keeps its exact base output.
    deadline = roster.grace_window_deadline()
    if deadline is not None:
        detail += (
            "; secret rotation grace window: open, "
            f"{max(0, int(deadline - time.time()))} s left "
            f"(until {int(deadline)})"
        )
    else:
        detail += "; secret rotation grace window: none open"
    return CheckResult("crew", True, detail)


# ── operator config ────────────────────────────────────────────────────────


def check_operator_config(config_dir=None) -> CheckResult:
    from .operator_config import OperatorConfig

    catalog = OperatorConfig(config_dir=config_dir) if config_dir else OperatorConfig()
    reports = catalog.check()
    total_rows = sum(report.row_count for report in reports)
    issues = [issue for report in reports for issue in report.issues]
    if not issues:
        present = sum(1 for report in reports if report.present)
        return CheckResult(
            "operator-config", True,
            f"{present}/4 operator files present, {total_rows} healthy rows",
        )
    first = issues[0].describe()
    return CheckResult(
        "operator-config", False,
        f"{len(issues)} skipped row(s); first: {first}",
        "run `herdr-brain config check` for the per-file report",
    )


# ── cutover rows: the two public URLs (PN-16 S4) ────────────────────────────

# The tts-plugin's managed config keys the doctor cares about. Both
# name phone-reachable URLs; neither is a secret.
PLUGIN_CONFIG_KEYS = ("NTFY_APPROVAL_URL", "WEB_URL")


def read_plugin_config(path) -> dict:
    """The tts-plugin's managed settings (``config.env``), read-only:
    only the two cutover keys, ``#`` comments and optional quotes
    stripped — the plugin's own managed-file format. A missing file is
    an empty value set (nothing configured), never an error."""
    values: dict[str, str] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.split("#", 1)[0].strip()
        for key in PLUGIN_CONFIG_KEYS:
            prefix = f"{key}="
            if stripped.startswith(prefix):
                raw = stripped[len(prefix):].strip()
                if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
                    raw = raw[1:-1]
                values[key] = raw
    return values


def _default_url_probe(url: str) -> tuple[bool, str]:
    """One bounded GET of the URL's ``/health``: any HTTP answer means
    the host answers (even a non-200 proves reachability); transport
    errors and timeouts name their reason. Read-only, tiny timeout,
    no state touched."""
    base = url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=1.0) as resp:
            return True, f"answers (HTTP {resp.status})"
    except urllib.error.HTTPError as exc:
        return True, f"answers (HTTP {exc.code})"
    except (OSError, ValueError) as exc:
        return False, f"{exc}"


def check_approval_url(
    url, probe: Optional[Callable[[str], tuple]] = None,
) -> CheckResult:
    """Whether the configured ntfy approval URL answers (PN-16 S4).
    Nothing configured is not a failure — the ntfy action buttons are
    simply off."""
    url = str(url or "").strip()
    if not url:
        return CheckResult(
            "approval-url", True,
            "no ntfy approval URL configured (the phone's action buttons are off)",
        )
    ok, reason = (probe or _default_url_probe)(url)
    if ok:
        return CheckResult(
            "approval-url", True, f"approval URL answers ({url}; {reason})",
        )
    return CheckResult(
        "approval-url", False,
        f"the configured ntfy approval URL does not answer: {reason} ({url})",
        "check NTFY_APPROVAL_URL in the tts-plugin config.env and the "
        "brain's public serve mapping",
    )


def check_web_url(web_url, brain_url) -> CheckResult:
    """Whether the plugin's configured ``WEB_URL`` host is the brain's
    remote host as ``qr`` resolves it (PN-16 S4). Hosts compare, never
    full URLs (the template ``{pane_id}`` lives in the path). Nothing
    configured is not a failure; a drift names both hosts."""
    web_url = str(web_url or "").strip()
    if not web_url:
        return CheckResult(
            "web-url", True,
            "no WEB_URL configured (the plugin's web redirect is off)",
        )
    web_host = urlsplit(web_url).hostname
    brain_host = urlsplit(str(brain_url or "").strip()).hostname
    if not brain_host:
        return CheckResult(
            "web-url", False,
            f"WEB_URL points at {web_host} but the brain has no resolved "
            "remote URL",
            "publish with `herdr-brain serve` or persist "
            "HERDR_BRAIN_REMOTE_URL (config.env), then fix WEB_URL below",
        )
    if web_host == brain_host:
        return CheckResult(
            "web-url", True,
            f"WEB_URL host matches the brain's remote host ({brain_host})",
        )
    return CheckResult(
        "web-url", False,
        f"WEB_URL points at {web_host} but the brain's remote host is "
        f"{brain_host}",
        "update WEB_URL in the tts-plugin config.env to the brain's "
        "public URL (`herdr-brain qr` prints it)",
    )


# ── the report ──────────────────────────────────────────────────────────────


def report(rows, out=None) -> int:
    """Prints the table (ok/FAIL, detail, repair) and returns the exit
    code: 0 every row ok, 1 any failed row."""
    import sys

    stream = out if out is not None else sys.stdout
    failed = False
    for row in rows:
        marker = "ok" if row.ok else "FAIL"
        if not row.ok:
            failed = True
        line = f"{marker} {row.name}: {row.detail}"
        if row.hint:
            line += f"\n     fix: {row.hint}"
        print(line, file=stream)
    return 1 if failed else 0


def run_all(
    state_dir,
    brain_port: int,
    crew_port: int,
    serve_status_text: Optional[str] = None,
    port_probe: Optional[Callable[[int], bool]] = None,
    plugin_values: Optional[dict] = None,
    brain_url: str = "",
) -> list[CheckResult]:
    """Every brain-side row in report order. ``plugin_values`` opts the
    caller into the cutover rows (PN-16 S4): callers that do not supply
    it keep the exact legacy row set."""
    probe = port_probe or _default_port_probe
    rows = list(check_ports(probe, brain_port, crew_port, is_self=_default_self_probe))
    if serve_status_text is not None:
        rows.append(check_root_443(serve_status_text, brain_port))
    if plugin_values is not None:
        rows.append(check_approval_url(plugin_values.get("NTFY_APPROVAL_URL")))
        rows.append(check_web_url(plugin_values.get("WEB_URL"), brain_url))
    rows.extend(check_push(state_dir))
    rows.append(check_crew(state_dir))
    rows.append(check_operator_config())
    return rows
