"""The port every multiplexer adapter implements.

Mirrors the verified :class:`~herdr_brain.herdr.HerdrClient` surface that
callers depend on today, plus ``capabilities()`` and ``probe()``.
Adapters that lack a surface raise :class:`~herdr_brain.mux.MuxRefusal`
instead of diverging per call — a second multiplexer is a module, not a
branch in every route.
"""

from __future__ import annotations

from typing import List, Optional, Protocol, runtime_checkable

from ..herdr import AgentInfo
from .capabilities import Capabilities, MuxProbe


@runtime_checkable
class MuxAdapter(Protocol):
    """One multiplexer behind the brain's pane surface."""

    def capabilities(self) -> Capabilities:
        """The declared, probed capability matrix of this adapter."""
        ...

    def probe(self) -> MuxProbe:
        """First-hand reachability check; adds facts, never capability cells."""
        ...

    def list_agents(self) -> List[AgentInfo]:
        ...

    def active_agent(self) -> Optional[AgentInfo]:
        ...

    def read_screen(
        self,
        pane_id: str,
        n_lines: Optional[int] = None,
        source: str = "visible",
        as_ansi: bool = False,
    ) -> str:
        ...

    def send_keys(self, pane_id: str, keys: List[str]) -> dict:
        ...

    def pane_run(self, pane_id: str, command: str) -> None:
        ...

    def send_prompt(self, pane_id: str, text: str, timeout_ms: Optional[int] = None) -> dict:
        ...

    def send_text(self, pane_id: str, text: str) -> None:
        """Types literal text WITHOUT Enter — the typing half of the
        free-text dialog recipe. herdr's ``pane send-text`` is the
        verified shape; adapters without one refuse ``unsupported``
        rather than approximating, exactly like any other surface."""
        ...

    def create_tab(
        self,
        label: str,
        cwd: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> dict:
        """``workspace_id`` is the herdr-only workspace targeting
        (parity-f7c S1b): adapters whose multiplexer has no workspaces
        keep the two-argument shape and are never called with it — the
        parameter has a default exactly so the contract stays
        additive."""
        ...

    def start_agent(
        self,
        name: str,
        kind: str,
        pane_id: str,
        timeout_ms: Optional[int] = None,
    ) -> str:
        ...

    def agent_wait(self, pane_id: str, until: str = "idle", timeout_ms: int = 15_000) -> None:
        ...

    def rename_tab(self, tab_id: str, label: str) -> None:
        """Renames a tab (P132-30). Adapters whose multiplexer has no
        rename verb refuse ``unsupported`` rather than approximating;
        an empty/whitespace label refuses ``refused`` before any spawn."""
        ...

    def close_tab(self, tab_id: str) -> None:
        """Closes a tab — destructive: every pane inside it goes with it
        (P132-30). Adapters without a close verb refuse ``unsupported``."""
        ...

    def rename_pane(self, pane_id: str, label: str) -> None:
        """Sets a pane's label (P132-30). A null-clear argv shape exists
        for no adapter, so an empty/whitespace label refuses ``refused``
        instead of guessing one."""
        ...

    def close_pane(self, pane_id: str) -> None:
        """Closes one pane (P132-30). Adapters without the verb refuse
        ``unsupported``."""
        ...

    def split_pane(self, pane_id: str, direction: str) -> dict:
        """Splits a pane, returning ``{"pane_id": <new pane id>}`` (P132-30).

        ``direction`` is the closed vocabulary ``right`` | ``down``; a
        split never moves focus. Adapters whose multiplexer cannot split
        refuse ``unsupported`` (zellij by contract, S4)."""
        ...
