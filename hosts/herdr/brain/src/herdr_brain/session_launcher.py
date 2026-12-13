"""The one harness source of truth for the PWA session routes.

Two lists, one registry (PN-17 S2):

- ``launchable_harnesses`` — the harness list ``GET /session/roots``
  PUBLISHES as the sheet's OFFER: the registry's canonical names minus
  a harness THIS HOST cannot start (opencode without its ``oa`` entry
  point), so what the "New" sheet lists is exactly what a launch can
  start on this host.
- ``resolve_launch_harness`` — what ``POST /session/new`` and
  ``POST /session/resume`` VALIDATE against: the registry's canonical
  names ALONE. The acceptance contract never moves with the offer: an
  alias never adds a harness, no client input becomes a command, and
  the routes keep answering ``unknown_harness`` exactly as before.

The availability probe runs its own throwaway ``zsh -ic`` process: it
never creates a tab, never sends keys, and never touches a live pane.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Optional

_logger = logging.getLogger(__name__)

OPENCODE_PROBE_TIMEOUT_S = 5.0


@lru_cache(maxsize=1)
def _registry_harnesses() -> tuple:
    """The registry's canonical names — the closed acceptance list."""
    from .transcript_readers.registry import default_registry

    return tuple(default_registry().harnesses())


def _run_probe_command(argv: list[str]) -> tuple[int, str]:
    """Runs one throwaway probe command, returning ``(exit, stdout)``.

    Test seam: the fail-closed pins stub THIS, never the operator's
    shell. The real path caps the child with a short timeout and
    captures output read-only.
    """
    import subprocess

    proc = subprocess.run(
        argv,
        capture_output=True,
        timeout=OPENCODE_PROBE_TIMEOUT_S,
        check=False,
    )
    return proc.returncode, (proc.stdout or b"").decode("utf-8", "replace")


@lru_cache(maxsize=1)
def opencode_shell_launchable() -> bool:
    """Whether THIS host can start an opencode launch the way
    ``create_session`` performs it (PN-17 S2): typing ``oa`` into the
    pane's interactive zsh, where the operator's dotfiles function
    resolves. Detected WITHOUT creating a tab, sending keys or running
    anything in a live pane: one throwaway ``zsh -ic 'whence -w oa'``
    asks the user's own interactive shell config whether the function
    exists.

    Fail-closed: a missing zsh, a non-zero answer, unusable output, a
    timeout or any probe error means NOT offered — the sheet then never
    promises a launch this host cannot start. The answer is logged once
    and frozen per process (like the registry list); a service restart
    re-asks. Tests inject the answer instead of running the probe.
    """
    import shutil

    zsh = shutil.which("zsh")
    if not zsh:
        answer, reason = False, "zsh not found on PATH"
    else:
        try:
            code, out = _run_probe_command([zsh, "-ic", "whence -w oa"])
        except Exception as exc:  # fail-closed: any error = not offered
            answer, reason = False, f"opencode launch probe failed: {exc!r}"
        else:
            # ``whence -w oa`` answers ``oa: function`` — the usable
            # check reads the NAME before the colon of some line.
            usable = any(
                line.split(":", 1)[0].strip() == "oa" for line in out.splitlines()
            )
            if code == 0 and usable:
                answer, reason = True, ""
            elif code == 0:
                answer, reason = False, "probe output unusable (no oa line)"
            else:
                answer, reason = (
                    False,
                    f"the interactive zsh does not resolve oa (exit {code})",
                )
    if not answer:
        # Logged ONCE: the lru_cache makes this function run one time
        # per process, so this line can never spam per request.
        _logger.info("opencode not offered: %s", reason)
    return answer


@lru_cache(maxsize=1)
def launchable_harnesses() -> tuple:
    """The harness list the sheet OFFERS (PN-17 S2): the registry's
    canonical names minus a harness this host cannot start. When
    opencode's ``oa`` entry point is missing, the sheet never offers
    it; every other name always stays. Acceptance reads the registry
    alone (:func:`resolve_launch_harness`), so the server contract
    never moves with the offer. Frozen per process like the registry
    list."""
    offered = list(_registry_harnesses())
    if "opencode" in offered and not opencode_shell_launchable():
        offered.remove("opencode")
    return tuple(offered)


def resolve_launch_harness(raw: Optional[str]) -> Optional[str]:
    """The canonical harness for client input, or None when the
    REGISTRY does not know it.

    Only surrounding whitespace and letter case are normalized; an
    alias or any unknown name resolves to None (the routes answer
    ``unknown_harness``). Registry-bound on purpose (PN-17 S2): the
    sheet's offer may shrink, the acceptance contract never does —
    resume keeps resolving exactly as before."""
    name = (raw or "").strip().lower()
    return name if name and name in _registry_harnesses() else None
