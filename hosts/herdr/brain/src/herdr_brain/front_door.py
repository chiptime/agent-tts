"""The front-door record (PN-16 S2/S3): what ``serve`` published.

``herdr-brain serve`` only PRINTS the tailscale command, so nothing
used to remember what was published — and nothing stopped an
``unserve`` from retiring a mapping that belongs to another service.
The record is a single 0600 JSON file under the state dir holding
NON-SECRET facts only: the target, the ports, the resolved URL, a
timestamp and the exact command the verb printed. A later ``serve``
replaces it. ``unserve`` compares the live mapping against this record
and refuses to retire what it did not publish.

The write follows the pairing/SDK-token discipline (``pairing.py``):
a unique sibling temp (O_EXCL, 0600) plus ``os.replace``, so readers
never see a half-written record and the file is never wider than 0600.

The live-mapping lookup follows the same ``Web``/``Handlers``/``Proxy``
shape ``ops_cli._tailscale_serve_url`` already parses — no second
parser of the tailscale status.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Optional

RECORD_NAME = "front-door.json"

# The record's whole vocabulary: non-secret facts only (C4). Anything
# outside this set is dropped on save — a secret can never sneak in.
RECORD_FIELDS = frozenset({
    "version",
    "target",
    "target_port",
    "port",
    "root",
    "url",
    "ts",
    "command",
})

RECORD_VERSION = 1


def record_path(state_dir) -> Path:
    return Path(state_dir) / RECORD_NAME


def save(state_dir, entry: dict) -> Path:
    """Persists the record ATOMICALLY and owner-only. Only the fields
    in ``RECORD_FIELDS`` survive — the record holds no secret."""
    from .pairing import ensure_private_dir

    path = record_path(state_dir)
    ensure_private_dir(path.parent)
    payload = {key: entry[key] for key in RECORD_FIELDS if key in entry}
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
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


def load(state_dir) -> Optional[dict]:
    """The current record, or ``None`` when there is none (or it is
    unreadable/corrupt — a broken record never pretends to prove
    ownership)."""
    try:
        text = record_path(state_dir).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def status_parses(status_text: str) -> bool:
    """Whether the recorded status is readable JSON at all. An
    unreadable status can never prove ownership — the caller must fail
    closed (the discipline ``doctor.check_root_443`` uses for the same
    case)."""
    try:
        json.loads(status_text)
    except (ValueError, TypeError):
        return False
    return True


def _names_port(key, port: int) -> bool:
    """A key naming ``port``: the bare port (``443``/``"443"``) or the
    ``"<host>:port"`` form — the same generic match doctor's 443 walk
    uses, for every port."""
    if isinstance(key, bool):  # bool is an int subclass; not a port key
        return False
    if isinstance(key, int):
        return key == port
    if isinstance(key, str):
        return key == str(port) or key.endswith(f":{port}")
    return False


def port_entry_exists(status_text: str, port: int) -> bool:
    """Whether the recorded status names ANY entry for ``port``, in
    every key form that names it (the bare port or ``"<host>:port"``),
    collected generically the way ``doctor`` walks 443 keys: the
    tailscale shape moved across versions, so only the TARGET
    extraction (``live_mapping_targets``) may assume a shape. A JSON
    that does not parse has no entry — ``status_parses`` decides that
    case first."""
    try:
        data = json.loads(status_text)
    except (ValueError, TypeError):
        return False
    found = False

    def _walk(node) -> None:
        nonlocal found
        if found or not isinstance(node, (dict, list)):
            return
        if isinstance(node, list):
            for item in node:
                _walk(item)
            return
        for key, value in node.items():
            if _names_port(key, port):
                found = True
                return
            _walk(value)

    _walk(data)
    return found


def live_mapping_targets(status_text: str, port: int) -> set[str]:
    """The proxy targets tailscale currently serves on ``port``, read
    from a RECORDED ``tailscale serve status --json`` (the same shape
    ``ops_cli._tailscale_serve_url`` parses). Unparseable input or no
    mapping on that port is an empty set — never an exception."""
    try:
        data = json.loads(status_text)
    except (ValueError, TypeError):
        return set()
    web = data.get("Web", {}) if isinstance(data, dict) else {}
    targets: set[str] = set()
    if not isinstance(web, dict):
        return targets
    suffix = f":{port}"
    for host_port, config in web.items():
        key = host_port if isinstance(host_port, str) else str(host_port)
        if key != str(port) and not key.endswith(suffix):
            continue
        handlers = config.get("Handlers", {}) if isinstance(config, dict) else {}
        if not isinstance(handlers, dict):
            continue
        for handler in handlers.values():
            if isinstance(handler, dict) and isinstance(handler.get("Proxy"), str):
                targets.add(handler["Proxy"])
    return targets


def timestamp() -> str:
    """The record's UTC ISO-8601 moment."""
    return time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
