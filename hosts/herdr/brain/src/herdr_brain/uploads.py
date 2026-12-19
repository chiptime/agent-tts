"""Pane upload storage (P132-14a): a pure, security-hardened mirror of
Collie ``bridge/uploads.ts``.

Attachments are saved to ``<state_dir>/uploads/`` and referenced by path
in a message; the agent reads them off disk. The server decides what a
file IS — never the client's ``Content-Type`` or filename:

- Raster images are sniffed strictly by magic bytes (png/jpg/gif/webp);
  a real PNG named ``note.txt`` still saves as ``.png``.
- SVG is refused on purpose — it is script-bearing markup, not a raster
  image — whatever it is named or claimed to be.
- Anything else must claim an allow-listed plain-text extension (or an
  equivalent Content-Type) AND be valid UTF-8 without NUL or stray
  control bytes; binary garbage wearing a ``.log`` name is refused.

The size cap lives here next to the sweep (one rule, two enforcers, in
the spirit of Collie's ``CREW_PROTOCOL.md`` §13): ``check_content_length``
rejects a declared oversized body BEFORE any buffering (strictly by
default; a caller that must tolerate multipart framing passes
``overhead_bytes=MULTIPART_OVERHEAD_BYTES`` explicitly), and
``read_bounded``/``save_upload`` enforce the hard byte cap WHILE
streaming, so an oversized payload never gets buffered whole in RAM —
the chunk iterator is abandoned mid-stream the moment the cap is crossed.

Storage is isolated by construction: the directory is 0700, each file is
0600 (``tmp`` + ``fsync`` + ``chmod`` + atomic ``os.replace``), and the
filename is built 100% server-side from a sanitized pane segment, a
base36 timestamp and a short UUID, so path traversal from ``pane_id`` or
the client filename is impossible.

``sweep_expired_uploads`` prunes files older than the TTL (48 h), with
an injectable clock for deterministic tests. It never follows symlinks
(a symlink entry is skipped without touching its target), ignores
subdirectories, and survives a missing directory or a file vanishing
mid-sweep.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat as stat_mod
import time
import uuid
from collections.abc import AsyncIterable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "DEFAULT_MAX_UPLOAD_BYTES",
    "DEFAULT_MAX_UPLOAD_MB",
    "DEFAULT_TTL_S",
    "IMAGE_EXTS",
    "MAX_MAX_UPLOAD_MB",
    "MAX_UPLOAD_OVERHEAD",
    "MIN_MAX_UPLOAD_MB",
    "MULTIPART_OVERHEAD_BYTES",
    "SNIFF_BYTES",
    "TEXT_EXTS",
    "TEXT_SNIFF_CONTROL_BYTES",
    "SavedUpload",
    "UploadError",
    "UploadInvalidError",
    "UploadTooLargeError",
    "UploadUnsupportedMediaError",
    "build_filename",
    "check_content_length",
    "ext_from_name",
    "looks_like_text",
    "max_upload_bytes",
    "read_bounded",
    "read_bounded_async",
    "resolve_upload_type",
    "safe_pane_segment",
    "save_upload",
    "save_upload_async",
    "sniff_image",
    "sweep_expired_uploads",
    "uploads_dir",
]

# ── limits (one rule, two enforcers: the pre-check and the stream cap) ───────

DEFAULT_MAX_UPLOAD_MB = 10
DEFAULT_MAX_UPLOAD_BYTES = DEFAULT_MAX_UPLOAD_MB * 1024 * 1024
MIN_MAX_UPLOAD_MB = 1
MAX_MAX_UPLOAD_MB = 50
_ENV_KNOB = "HERDR_BRAIN_MAX_UPLOAD_MB"

#: Multipart wraps the file in a boundary + part headers, so a
#: legitimately-sized file arrives a little over the cap on the wire.
#: ``check_content_length`` is STRICT by default (``content_length >
#: max_bytes`` is refused); a caller that checks the *encoded* body opts
#: in to this slack by passing ``overhead_bytes=MULTIPART_OVERHEAD_BYTES``.
#: The hard byte cap is enforced on the file content itself by the
#: streaming read.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

#: Backwards-compatible alias of :data:`MULTIPART_OVERHEAD_BYTES`.
MAX_UPLOAD_OVERHEAD = MULTIPART_OVERHEAD_BYTES

#: TTL after which an upload is swept. Uploads are referenced by path in
#: one message and read once; after 48 h they are single-use history.
DEFAULT_TTL_S = 48 * 3600

# ── sniffing ─────────────────────────────────────────────────────────────────

#: Leading bytes ``sniff_image`` needs: WebP's is the longest signature —
#: "RIFF" at 0 plus "WEBP" at 8 — twelve bytes.
SNIFF_BYTES = 12

#: The image formats accepted, as bare lowercase extensions.
IMAGE_EXTS: tuple[str, ...] = ("png", "jpg", "gif", "webp")

#: The plain-text formats accepted by extension. The set is Collie's
#: ``TEXT_EXTS``: the things harnesses actually read off a path today.
TEXT_EXTS: frozenset[str] = frozenset(
    {
        "md", "markdown", "txt", "json", "jsonl", "yaml", "yml", "toml",
        "csv", "tsv", "log", "xml", "html", "htm", "css", "js", "jsx",
        "mjs", "cjs", "ts", "tsx", "py", "go", "rs", "sh", "bash", "sql",
        "diff", "patch",
    }
)

#: Control bytes a real text file DOES contain: tab, the line/page breaks,
#: and ESC — a ``.log`` with ANSI colour in it is still a log. Every other
#: byte below 0x20, NUL included, plus DEL, means binary.
TEXT_SNIFF_CONTROL_BYTES = frozenset({0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x1B})

_IMAGE_MIMES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}

_TEXT_MIMES = {
    "md": "text/markdown",
    "markdown": "text/markdown",
    "json": "application/json",
    "jsonl": "application/x-ndjson",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "toml": "application/toml",
    "csv": "text/csv",
    "tsv": "text/tab-separated-values",
    "html": "text/html",
    "htm": "text/html",
    "css": "text/css",
    "js": "text/javascript",
    "mjs": "text/javascript",
    "cjs": "text/javascript",
    "xml": "application/xml",
}

#: Content-Type → text extension, used only when the client filename
#: carries no usable extension. A claimed image type maps to nothing.
_CONTENT_TYPE_EXTS = {
    "text/plain": "txt",
    "text/markdown": "md",
    "application/json": "json",
    "application/x-ndjson": "jsonl",
    "application/yaml": "yaml",
    "text/yaml": "yaml",
    "application/toml": "toml",
    "text/csv": "csv",
    "text/tab-separated-values": "tsv",
    "text/x-log": "log",
    "application/xml": "xml",
    "text/xml": "xml",
    "text/html": "html",
    "text/css": "css",
    "text/javascript": "js",
    "application/javascript": "js",
    "text/x-python": "py",
    "text/x-diff": "diff",
    "text/x-patch": "patch",
    "text/x-sh": "sh",
}

# ── typed errors (P132-14b maps http_status straight onto the response) ──────


class UploadError(Exception):
    """Base class for every upload refusal."""

    http_status = 400


class UploadTooLargeError(UploadError):
    """Payload exceeds the configured cap — maps to HTTP 413."""

    http_status = 413


class UploadInvalidError(UploadError):
    """Empty or structurally unusable payload — maps to HTTP 400."""

    http_status = 400


class UploadUnsupportedMediaError(UploadError):
    """Type not on the allow-list (or a lie about it) — maps to HTTP 415."""

    http_status = 415


# ── size cap ─────────────────────────────────────────────────────────────────


def max_upload_bytes(env: Mapping[str, str] | None = None) -> int:
    """Resolve the upload cap in bytes from ``HERDR_BRAIN_MAX_UPLOAD_MB``.

    A numeric value is clamped safely into ``MIN..MAX`` MiB (the knob can
    never disable the cap); a missing or non-numeric value falls back to
    the 10 MiB default cleanly.
    """
    source = os.environ if env is None else env
    raw = source.get(_ENV_KNOB)
    if raw is None:
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        mb = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_MAX_UPLOAD_BYTES
    mb = min(max(mb, MIN_MAX_UPLOAD_MB), MAX_MAX_UPLOAD_MB)
    return mb * 1024 * 1024


def check_content_length(
    declared: int | str | None, max_bytes: int, overhead_bytes: int = 0
) -> None:
    """Reject a declared ``Content-Length`` that is already too big.

    Pure pre-check so the handler can refuse BEFORE buffering: ``None`` or
    an unparseable value is NOT oversize here (the streaming cap catches a
    lying client). The check is strict — ``declared > max_bytes`` raises —
    unless the caller passes ``overhead_bytes`` (for example
    :data:`MULTIPART_OVERHEAD_BYTES`) to tolerate multipart framing on the
    encoded body; the hard byte cap is the stream's job.
    """
    if declared is None:
        return
    try:
        body = int(str(declared).strip())
    except (TypeError, ValueError):
        return
    if body > max_bytes + max(0, int(overhead_bytes)):
        raise UploadTooLargeError(
            f"declared content-length {body} exceeds the {max_bytes} byte upload cap"
        )


def _append_bounded(buf: bytearray, chunk: object, max_bytes: int) -> None:
    """Append ``chunk`` to ``buf`` only if the result stays within the cap.

    The cap is checked BEFORE the append, so a single huge chunk is never
    copied into the buffer.
    """
    if not isinstance(chunk, (bytes, bytearray, memoryview)):
        raise UploadInvalidError("upload chunks must be bytes")
    size = chunk.nbytes if isinstance(chunk, memoryview) else len(chunk)
    if len(buf) + size > max_bytes:
        raise UploadTooLargeError(f"upload exceeds the {max_bytes} byte cap")
    buf += chunk


def read_bounded(chunks: Iterable[bytes], max_bytes: int) -> bytes:
    """Fold a chunk iterator into bytes, refusing past ``max_bytes``.

    The cap is checked BEFORE each chunk is appended, so an oversized
    payload raises without ever buffering the offending chunk or pulling
    the remaining ones — the iterator is abandoned mid-stream.
    """
    buf = bytearray()
    for chunk in chunks:
        _append_bounded(buf, chunk, max_bytes)
    return bytes(buf)


async def read_bounded_async(
    chunks: AsyncIterable[bytes] | Iterable[bytes], max_bytes: int
) -> bytes:
    """Async twin of :func:`read_bounded` with the same early-stop contract.

    Accepts an async iterable of chunks or a plain sync iterable.
    """
    buf = bytearray()
    if hasattr(chunks, "__aiter__"):
        async for chunk in chunks:  # type: ignore[union-attr]
            _append_bounded(buf, chunk, max_bytes)
    else:
        for chunk in chunks:  # type: ignore[union-attr]
            _append_bounded(buf, chunk, max_bytes)
    return bytes(buf)


# ── type resolution: bytes decide, names only nominate text ──────────────────


def sniff_image(head: bytes) -> tuple[str, str] | None:
    """The ``(ext, mime)`` implied by a file's leading bytes, or ``None``.

    Pure: raster images are recognised strictly by magic bytes, so a lie
    about the type is impossible for every format with a signature.
    """
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", _IMAGE_MIMES["png"]
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg", _IMAGE_MIMES["jpg"]
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif", _IMAGE_MIMES["gif"]
    if len(head) >= SNIFF_BYTES and head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "webp", _IMAGE_MIMES["webp"]
    return None


_BOMS = (
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)
_SVG_NAME = rb"(?:[a-z0-9_.-]+:)?svg(?![a-z0-9_.-])"
_SVG_ROOT = re.compile(rb"<" + _SVG_NAME, re.IGNORECASE)
_SVG_ANYWHERE = re.compile(rb"<svg", re.IGNORECASE)
_SVG_DOCTYPE = re.compile(rb"<!doctype\s+" + _SVG_NAME, re.IGNORECASE)
_DOCTYPE_START = re.compile(rb"<!doctype", re.IGNORECASE)
_LEADING_JUNK = re.compile(rb"[ \t\r\n\x0b\x0c\xef\xbb\xbf]*")
#: Tokens that matter while skipping a ``<!DOCTYPE ...>``: a comment, a
#: quote, an internal-subset bracket, or the closing ``>``.
_DOCTYPE_TOKEN = re.compile(rb"<!--|[\"'\[\]>]")


def _decode_bom(data: bytes) -> bytes:
    """Strip a leading BOM; re-encode UTF-16/32 payloads as UTF-8 so the
    markup scan sees real ASCII instead of NUL-interleaved bytes."""
    for bom, codec in _BOMS:
        if data.startswith(bom):
            if codec == "utf-8":
                return data[len(bom) :]
            return data.decode(codec, errors="ignore").encode("utf-8", errors="ignore")
    return data


def _skip_doctype(data: bytes, start: int) -> int:
    """Index just past the ``>`` closing the DOCTYPE at ``start``, or -1.

    Tracks quotes, ``[...]`` internal-subset nesting and comments, so a
    ``>`` inside ``<!ENTITY a "b">`` does not end the declaration early.
    """
    pos = start + 2
    depth = 0
    while True:
        match = _DOCTYPE_TOKEN.search(data, pos)
        if match is None:
            return -1
        token = match.group()
        if token == b"<!--":
            end = data.find(b"-->", match.end())
            if end == -1:
                return -1
            pos = end + 3
        elif token in (b'"', b"'"):
            end = data.find(token, match.end())
            if end == -1:
                return -1
            pos = end + 1
        elif token == b"[":
            depth += 1
            pos = match.end()
        elif token == b"]":
            depth = max(0, depth - 1)
            pos = match.end()
        elif depth == 0:  # ">" closing the declaration
            return match.end()
        else:  # ">" inside the internal subset
            pos = match.end()


def _looks_like_svg(data: bytes) -> bool:
    """Script-bearing markup — refused whatever it is named or claimed.

    The scan walks the WHOLE payload linearly (it is already bounded by
    the upload cap) past everything a parser skips before the root
    element: BOMs (UTF-8/16/32), whitespace, XML prolog / processing
    instructions, comments and ``<!DOCTYPE>`` declarations (internal
    subsets included), however long the padding is. A ``<!DOCTYPE svg``
    is refused outright. An unterminated prolog, comment or DOCTYPE fails
    closed when ``<svg`` appears anywhere after it.
    """
    data = _decode_bom(data)
    head = data[:512].lower()
    if b"<?xml" in head and b"<svg" in head:
        return True
    pos = 0
    while True:
        pos = _LEADING_JUNK.match(data, pos).end()  # type: ignore[union-attr]
        if _SVG_DOCTYPE.match(data, pos):
            return True
        if _DOCTYPE_START.match(data, pos):
            end = _skip_doctype(data, pos)
        elif data.startswith(b"<?", pos):
            end = data.find(b"?>", pos + 2)
            end = -1 if end == -1 else end + 2
        elif data.startswith(b"<!--", pos):
            end = data.find(b"-->", pos + 4)
            end = -1 if end == -1 else end + 3
        elif data.startswith(b"<!", pos):
            end = data.find(b">", pos + 2)
            end = -1 if end == -1 else end + 1
        else:
            return _SVG_ROOT.match(data, pos) is not None
        if end == -1:
            return _SVG_ANYWHERE.search(data, pos) is not None
        pos = end


def ext_from_name(name: str) -> str | None:
    """The bare lowercase extension a filename claims, or ``None``.

    The last dot wins, a leading dot is not an extension (``.gitignore``
    claims nothing), and only plain alphanumerics pass — the saved
    filename is built from this string, so nothing path-shaped survives.
    """
    dot = name.rfind(".")
    if dot <= 0 or dot == len(name) - 1:
        return None
    ext = name[dot + 1 :].lower()
    return ext if re.fullmatch(r"[a-z0-9]+", ext) else None


def ext_from_content_type(content_type: str | None) -> str | None:
    """Map a declared Content-Type onto the text extension it claims."""
    if not content_type:
        return None
    base = content_type.split(";", 1)[0].strip().lower()
    return _CONTENT_TYPE_EXTS.get(base)


def _declares_image_type(content_type: str | None) -> bool:
    if not content_type:
        return False
    base = content_type.split(";", 1)[0].strip().lower()
    return base.startswith("image/")


def looks_like_text(data: bytes) -> bool:
    """Whether the payload is valid UTF-8 text: no NUL, no stray controls.

    A binary that survives without a single stray control byte is not a
    file this check was ever going to catch — the allow-list already made
    the extension claim it. ESC/tab/line-breaks are text; NUL and DEL are
    not.
    """
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    for byte in data:
        if byte == 0x7F or (byte < 0x20 and byte not in TEXT_SNIFF_CONTROL_BYTES):
            return False
    return True


def resolve_upload_type(
    filename: str, content_type: str | None, data: bytes
) -> tuple[str, str]:
    """THE WHOLE ACCEPT DECISION: ``(ext, mime)`` to save under, or raise.

    Bytes first — an image is what its signature says, whatever it is
    called. SVG is refused outright. Then the name (or Content-Type when
    the name claims no extension) nominates a text format against the
    allow-list, with the bytes as a veto: plain text pretending to be
    ``.png`` is refused, and binary wearing ``.log`` is refused.
    """
    image = sniff_image(data[:SNIFF_BYTES])
    if image is not None:
        return image
    if _looks_like_svg(data):
        raise UploadUnsupportedMediaError("SVG uploads are not accepted")
    if _declares_image_type(content_type):
        # The client explicitly claimed an image; the bytes carry no
        # raster signature, so the claim is a lie in either direction —
        # refuse instead of saving mislabeled text.
        raise UploadUnsupportedMediaError(
            "content-type claims an image but the bytes are not one"
        )
    claimed = ext_from_name(filename) or ext_from_content_type(content_type)
    if claimed is None or claimed not in TEXT_EXTS:
        raise UploadUnsupportedMediaError(
            f"upload type not allowed (claimed {filename or content_type or 'nothing'})"
        )
    if not looks_like_text(data):
        raise UploadUnsupportedMediaError(
            "payload is not valid plain text for its claimed type"
        )
    return claimed, _TEXT_MIMES.get(claimed, "text/plain")


# ── isolated storage ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SavedUpload:
    """One stored attachment and everything a reply needs to reference it."""

    path: Path
    filename: str
    mime: str
    size_bytes: int
    sha256_prefix: str
    created_at: float


def uploads_dir(state_dir: str | os.PathLike[str]) -> Path:
    """The isolated attachment directory: ``<state_dir>/uploads``."""
    return Path(state_dir) / "uploads"


def safe_pane_segment(pane_id: str | None) -> str:
    """Strip a pane id down to a safe filename segment.

    Anything outside ``[A-Za-z0-9_-]`` — slashes, dots, NUL, unicode — is
    removed, the segment is capped at 32 chars, and an empty result falls
    back to ``"pane"``. Path traversal is impossible by construction.
    """
    segment = re.sub(r"[^A-Za-z0-9_-]", "", pane_id or "")[:32]
    return segment or "pane"


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _ts36(now: float) -> str:
    n = max(0, int(now))
    out = ""
    while True:
        out = _B36[n % 36] + out
        n //= 36
        if n == 0:
            break
    return out


def build_filename(pane_id: str | None, ext: str, now: float) -> str:
    """A server-generated name: ``<safe_pane>-<ts36>-<uuid8>.<ext>``.

    The client's filename is never used for the path — only its
    extension, via :func:`resolve_upload_type` — so no client input can
    steer where the file lands.
    """
    return f"{safe_pane_segment(pane_id)}-{_ts36(now)}-{uuid.uuid4().hex[:8]}.{ext}"


def _ensure_uploads_dir(state_dir: str | os.PathLike[str]) -> Path:
    directory = uploads_dir(state_dir)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)  # umask may have stripped the mkdir mode
    return directory


def _persist(directory: Path, filename: str, data: bytes) -> Path:
    """Atomic write: ``tmp`` + ``fsync`` + ``0600`` + ``os.replace``."""
    final = directory / filename
    tmp = directory / (filename + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(tmp, 0o600)
    os.replace(tmp, final)
    return final


def _finalize(
    state_dir: str | os.PathLike[str],
    pane_id: str | None,
    filename: str,
    content_type: str | None,
    data: bytes,
    now: float | None,
) -> SavedUpload:
    if not data:
        raise UploadInvalidError("empty upload (0 bytes)")
    ext, mime = resolve_upload_type(filename, content_type, data)
    created_at = time.time() if now is None else float(now)
    directory = _ensure_uploads_dir(state_dir)
    name = build_filename(pane_id, ext, created_at)
    final = _persist(directory, name, data)
    return SavedUpload(
        path=final,
        filename=name,
        mime=mime,
        size_bytes=len(data),
        sha256_prefix=hashlib.sha256(data).hexdigest()[:16],
        created_at=created_at,
    )


def _read_content(content: bytes | Iterable[bytes], max_bytes: int) -> bytes:
    if isinstance(content, (bytes, bytearray, memoryview)):
        data = bytes(content)
        if len(data) > max_bytes:
            raise UploadTooLargeError(f"upload exceeds the {max_bytes} byte cap")
        return data
    return read_bounded(content, max_bytes)


async def _read_content_async(
    content: bytes | AsyncIterable[bytes] | Iterable[bytes], max_bytes: int
) -> bytes:
    if isinstance(content, (bytes, bytearray, memoryview)):
        data = bytes(content)
        if len(data) > max_bytes:
            raise UploadTooLargeError(f"upload exceeds the {max_bytes} byte cap")
        return data
    return await read_bounded_async(content, max_bytes)


def save_upload(
    *,
    state_dir: str | os.PathLike[str],
    pane_id: str | None,
    filename: str = "",
    content_type: str | None = "",
    content: bytes | Iterable[bytes],
    max_bytes: int | None = None,
    now: float | None = None,
) -> SavedUpload:
    """Validate, type-sniff and atomically store one upload.

    ``content`` may be a bytes object or a (sync) chunk iterator; the
    hard byte cap is enforced while streaming. ``max_bytes`` defaults to
    :func:`max_upload_bytes` (the ``HERDR_BRAIN_MAX_UPLOAD_MB`` knob).
    """
    cap = max_upload_bytes() if max_bytes is None else int(max_bytes)
    data = _read_content(content, cap)
    return _finalize(state_dir, pane_id, filename, content_type, data, now)


async def save_upload_async(
    *,
    state_dir: str | os.PathLike[str],
    pane_id: str | None,
    filename: str = "",
    content_type: str | None = "",
    content: bytes | AsyncIterable[bytes] | Iterable[bytes],
    max_bytes: int | None = None,
    now: float | None = None,
) -> SavedUpload:
    """Async twin of :func:`save_upload`.

    ``content`` may be bytes, an async chunk iterable, or a sync chunk
    iterable.
    """
    cap = max_upload_bytes() if max_bytes is None else int(max_bytes)
    data = await _read_content_async(content, cap)
    return _finalize(state_dir, pane_id, filename, content_type, data, now)


# ── TTL sweep ────────────────────────────────────────────────────────────────


def sweep_expired_uploads(
    uploads_path: str | os.PathLike[str],
    *,
    now: float | None = None,
    ttl_s: float = DEFAULT_TTL_S,
) -> int:
    """Delete regular files in the uploads dir older than ``ttl_s``.

    Best-effort throughout: a missing directory (nothing uploaded yet) is
    not an error; symlinks are SKIPPED — never followed, so a link's
    target outside the uploads dir is never touched; subdirectories are
    ignored; a file vanishing between stat and unlink is skipped. Returns
    the count of files actually removed. ``now`` is injectable so tests
    are deterministic.
    """
    directory = Path(uploads_path)
    try:
        names = os.listdir(directory)
    except (FileNotFoundError, NotADirectoryError):
        return 0
    if now is None:
        now = time.time()
    deadline = float(now) - float(ttl_s)
    removed = 0
    for name in names:
        path = directory / name
        try:
            st = os.lstat(path)  # lstat: never follows symlinks
            if stat_mod.S_ISLNK(st.st_mode) or not stat_mod.S_ISREG(st.st_mode):
                continue
            if st.st_mtime < deadline:
                os.unlink(path)
                removed += 1
        except FileNotFoundError:
            continue  # vanished between listdir and stat/unlink
        except OSError:
            continue  # unreadable/undeletable entry — skip, keep sweeping
    return removed
