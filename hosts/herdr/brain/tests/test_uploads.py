"""Pure uploads module (P132-14a): security-hardened attachment storage
mirroring Collie ``bridge/uploads.ts`` — magic-byte sniffing that beats
any client Content-Type or filename, a 10 MiB streaming cap enforced
BEFORE unbounded buffering, SVG and fake-image refusal, sanitized
server-side filenames in an isolated 0700/0600 ``<state_dir>/uploads``
directory, and a 48 h TTL sweep that never follows symlinks.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import random
import re
import stat

import pytest

from herdr_brain import uploads
from herdr_brain.uploads import (
    DEFAULT_MAX_UPLOAD_BYTES,
    DEFAULT_MAX_UPLOAD_MB,
    DEFAULT_TTL_S,
    MAX_UPLOAD_OVERHEAD,
    MULTIPART_OVERHEAD_BYTES,
    SavedUpload,
    UploadInvalidError,
    UploadTooLargeError,
    UploadUnsupportedMediaError,
    check_content_length,
    ext_from_name,
    looks_like_text,
    max_upload_bytes,
    read_bounded,
    read_bounded_async,
    save_upload,
    save_upload_async,
    sniff_image,
    sweep_expired_uploads,
    uploads_dir,
)

MIB = 1 << 20
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff\xe0"
GIF_MAGIC = b"GIF89a"
GIF87_MAGIC = b"GIF87a"
WEBP_MAGIC = b"RIFF\x12\x00\x00\x00WEBP"
TEXT = b"hello world\n"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
SVG_XML = b'<?xml version="1.0" encoding="UTF-8"?><svg xmlns="http://www.w3.org/2000/svg"/>'
ELF = b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 16
ZIP = b"PK\x03\x04\x14\x00\x00\x00" + b"\x00" * 16

# Server-generated name contract: <safe_pane>-<ts36>-<uuid8>.<ext>, no
# character outside [A-Za-z0-9_-] in the pane segment.
NAME_RE = re.compile(
    r"^(?P<pane>[A-Za-z0-9_-]{1,32})-(?P<ts>[0-9a-z]+)-(?P<u>[0-9a-f]{8})\.(?P<ext>[a-z0-9]+)$"
)


def save(state_dir, filename, content, pane="pane", ct="", **kw):
    return save_upload(
        state_dir=state_dir,
        pane_id=pane,
        filename=filename,
        content_type=ct,
        content=content,
        **kw,
    )


# ── S1: size cap & early rejection ───────────────────────────────────────────


class TestMaxUploadBytes:
    def test_default_is_10_mib(self):
        assert DEFAULT_MAX_UPLOAD_MB == 10
        assert DEFAULT_MAX_UPLOAD_BYTES == 10 * MIB
        assert max_upload_bytes({}) == 10 * MIB

    def test_missing_env_uses_default(self, monkeypatch):
        monkeypatch.delenv("HERDR_BRAIN_MAX_UPLOAD_MB", raising=False)
        assert max_upload_bytes() == 10 * MIB

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("25", 25 * MIB),
            ("1", 1 * MIB),
            ("50", 50 * MIB),
            ("0", 1 * MIB),  # clamped into the positive range
            ("-3", 1 * MIB),
            ("51", 50 * MIB),  # clamped at the top
        ],
    )
    def test_numeric_env_clamped_to_1_50(self, raw, expected):
        assert max_upload_bytes({"HERDR_BRAIN_MAX_UPLOAD_MB": raw}) == expected

    @pytest.mark.parametrize("raw", ["abc", "", "10.5", "ten", "  "])
    def test_invalid_env_falls_back_cleanly(self, raw):
        assert max_upload_bytes({"HERDR_BRAIN_MAX_UPLOAD_MB": raw}) == 10 * MIB


class TestCheckContentLength:
    def test_strict_by_default_one_byte_over_raises(self):
        # S1: a declared length over the cap is refused with NO hidden slack.
        with pytest.raises(UploadTooLargeError):
            check_content_length(101, max_bytes=100)
        with pytest.raises(UploadTooLargeError):
            check_content_length(1 * MIB + 1, 1 * MIB)

    def test_oversize_declared_raises(self):
        cap = 1 * MIB
        with pytest.raises(UploadTooLargeError):
            check_content_length(cap + MULTIPART_OVERHEAD_BYTES + 1, cap)

    def test_exact_cap_passes(self):
        check_content_length(100, max_bytes=100)
        check_content_length(1 * MIB, 1 * MIB)

    def test_explicit_multipart_overhead_is_opt_in(self):
        # Collie uploads.ts: a legitimately-sized file arrives a little over
        # the cap on the wire (multipart boundary + part headers); a caller
        # checking the ENCODED body opts in to that slack explicitly.
        cap = 1 * MIB
        check_content_length(cap + 1, cap, overhead_bytes=MULTIPART_OVERHEAD_BYTES)
        check_content_length(
            cap + MULTIPART_OVERHEAD_BYTES, cap, overhead_bytes=MULTIPART_OVERHEAD_BYTES
        )
        with pytest.raises(UploadTooLargeError):
            check_content_length(
                cap + MULTIPART_OVERHEAD_BYTES + 1,
                cap,
                overhead_bytes=MULTIPART_OVERHEAD_BYTES,
            )

    def test_overhead_alias_is_kept(self):
        assert MAX_UPLOAD_OVERHEAD == MULTIPART_OVERHEAD_BYTES == 64 * 1024

    def test_missing_or_garbage_is_not_oversize(self):
        check_content_length(None, 1 * MIB)
        check_content_length("", 1 * MIB)
        check_content_length("garbage", 1 * MIB)


class TestStreamingCap:
    def test_read_bounded_early_stop_on_oversize(self):
        pulled: list[int] = []

        def gen():
            for i in range(10):
                pulled.append(i)
                yield b"x" * MIB

        with pytest.raises(UploadTooLargeError):
            read_bounded(gen(), 2 * MIB)
        # Pulled exactly up to the first over-cap chunk, then stopped: the
        # remaining 7 MiB were never pulled or buffered.
        assert pulled == [0, 1, 2]

    def test_read_bounded_exact_cap_passes(self):
        data = read_bounded([b"a" * MIB, b"b" * MIB], 2 * MIB)
        assert len(data) == 2 * MIB

    def test_read_bounded_async_early_stop(self):
        pulled: list[int] = []

        async def agen():
            for i in range(10):
                pulled.append(i)
                yield b"y" * MIB

        with pytest.raises(UploadTooLargeError):
            asyncio.run(read_bounded_async(agen(), 2 * MIB))
        assert pulled == [0, 1, 2]

    def test_oversized_chunk_is_rejected_before_it_is_buffered(self, monkeypatch):
        # S1 check-before-append: a single huge chunk must never be copied
        # into the buffer: the cap error must fire while the buffer still
        # holds only the previously accepted bytes.
        buffers: list[bytearray] = []

        class Spy(bytearray):
            def __init__(self, *a):
                super().__init__(*a)
                buffers.append(self)

        monkeypatch.setattr(uploads, "bytearray", Spy, raising=False)
        with pytest.raises(UploadTooLargeError):
            read_bounded([b"ab", b"x" * 1000], 10)
        assert len(buffers) == 1 and bytes(buffers[0]) == b"ab"

        buffers.clear()

        async def agen():
            yield b"ab"
            yield b"x" * 1000

        with pytest.raises(UploadTooLargeError):
            asyncio.run(read_bounded_async(agen(), 10))
        assert len(buffers) == 1 and bytes(buffers[0]) == b"ab"

    def test_chunks_summing_exactly_to_cap_pass_one_more_byte_fails(self):
        assert read_bounded([b"abc", b"de"], 5) == b"abcde"
        with pytest.raises(UploadTooLargeError):
            read_bounded([b"abc", b"def"], 5)

    def test_streamed_save_over_cap_raises_and_writes_nothing(self, tmp_path):
        def gen():
            yield PNG_MAGIC
            yield b"\x00" * (11 * MIB)

        with pytest.raises(UploadTooLargeError):
            save(tmp_path, "big.png", gen())
        target = uploads_dir(tmp_path)
        assert not target.exists() or list(target.iterdir()) == []


# ── S2: magic bytes win; SVG rejected; plain-text allowlist ─────────────────


class TestSniffImage:
    @pytest.mark.parametrize(
        "head,ext,mime",
        [
            (PNG_MAGIC, "png", "image/png"),
            (JPEG_MAGIC, "jpg", "image/jpeg"),
            (GIF_MAGIC, "gif", "image/gif"),
            (GIF87_MAGIC, "gif", "image/gif"),
            (WEBP_MAGIC, "webp", "image/webp"),
        ],
    )
    def test_all_raster_magics(self, head, ext, mime):
        assert sniff_image(head) == (ext, mime)

    def test_riff_without_webp_is_not_an_image(self):
        assert sniff_image(b"RIFF\x00\x00\x00\x00WAVEfmt ") is None

    def test_no_match(self):
        assert sniff_image(TEXT) is None
        assert sniff_image(b"") is None
        assert sniff_image(PNG_MAGIC[:7]) is None  # truncated magic


class TestMagicBytesWin:
    def test_png_renamed_txt_saves_png(self, tmp_path):
        up = save(tmp_path, "note.txt", PNG_MAGIC + b"\x00\x00\x01\x00")
        assert up.filename.endswith(".png")
        assert up.mime == "image/png"

    def test_jpeg_claiming_text_type_saves_jpg(self, tmp_path):
        up = save(tmp_path, "notes.md", JPEG_MAGIC + b"rest", ct="text/plain")
        assert up.filename.endswith(".jpg") and up.mime == "image/jpeg"

    def test_plain_text_named_fake_png_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "fake.png", TEXT)

    def test_plain_text_claiming_image_png_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "note.txt", TEXT, ct="image/png")

    @pytest.mark.parametrize(
        "name,ct",
        [
            ("logo.svg", "image/svg+xml"),
            ("logo.txt", "text/plain"),
            ("logo", ""),
            ("logo.md", "text/markdown"),
        ],
    )
    def test_svg_rejected_regardless_of_name_or_type(self, tmp_path, name, ct):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, name, SVG, ct=ct)

    @pytest.mark.parametrize(
        "name,ct",
        [
            ("note.txt", "text/plain"),
            ("note.md", ""),
            ("logo.svg", "image/svg+xml"),
            ("logo", ""),
            ("note.html", "text/html"),
        ],
    )
    def test_utf8_bom_svg_rejected_and_not_written(self, tmp_path, name, ct):
        # S2 security: a UTF-8 BOM in front of <svg/> must never bypass the guard.
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, name, b"\xef\xbb\xbf<svg/>", ct=ct)
        target = uploads_dir(tmp_path)
        assert not target.exists() or list(target.iterdir()) == []

    @pytest.mark.parametrize(
        "payload",
        [
            b"\xef\xbb\xbf<svg/>",
            b"\xef\xbb\xbf  \n<svg xmlns='http://www.w3.org/2000/svg'/>",
            b"\xef\xbb\xbf<?xml version='1.0'?><svg/>",
            b"<?xml version='1.0'?>\n<!DOCTYPE svg PUBLIC 'x' 'y'>\n<svg/>",
            b"<!-- hi --><svg/>",
            b"\xef\xbb\xbf<!-- a --> <!-- b -->\n<svg onload=alert(1)/>",
            b"<SVG/>",
            b"<svg:svg xmlns:svg='http://www.w3.org/2000/svg'/>",
            b"\xff\xfe" + "<svg/>".encode("utf-16-le"),
            b"\xfe\xff" + "<svg/>".encode("utf-16-be"),
            b"<!-- never closed <svg/>",
        ],
    )
    def test_svg_hidden_behind_bom_prolog_or_comment_rejected(self, tmp_path, payload):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "note.txt", payload, ct="text/plain")

    @pytest.mark.parametrize(
        "payload",
        [
            # DOCTYPE with an internal subset: the '>' inside <!ENTITY> must
            # not end the declaration early.
            b'<!DOCTYPE svg [ <!ENTITY a "b"> ]><svg onload=1/>',
            b'<!DOCTYPE foo [ <!ENTITY a "b"> <!ENTITY c \'>\'> ]>\n<svg/>',
            b'<!DOCTYPE foo [ <!-- ] > " --> <!ENTITY a "]"> ]><svg/>',
            b"\xef\xbb\xbf<!doctype SVG PUBLIC 'x' 'y'><svg/>",
            b"<!DOCTYPE svg:svg><svg:svg/>",
            b"<!DOCTYPE foo [ <!ENTITY a 'b'> <svg/>",  # unterminated: fail closed
            # Padding / comments longer than any fixed scan window.
            b" " * 9000 + b"<svg/>",
            b"<!--" + b"x" * 9000 + b"-->" + b"<svg/>",
            b"\n".join([b"<!-- c -->"] * 2000) + b"<svg/>",
            b" " * 100_000 + b"<?xml version='1.0'?>" + b"<svg/>",
            b"<!--" + b"x" * 9000 + b" <svg/>",  # unterminated comment
        ],
    )
    def test_svg_evasion_via_doctype_subset_or_long_padding_rejected(
        self, tmp_path, payload
    ):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "note.txt", payload, ct="text/plain")
        target = uploads_dir(tmp_path)
        assert not target.exists() or list(target.iterdir()) == []

    @pytest.mark.parametrize(
        "payload",
        [
            b" " * 9000 + b"plain text\n",
            b"<!--" + b"x" * 9000 + b"-->\nplain text\n",
            b'<!DOCTYPE html [ <!ENTITY a "b"> ]>\nhello <svg> in prose\n',
            b"<!DOCTYPE html>\n<p>no svg root</p>\n",
        ],
    )
    def test_long_padding_or_doctype_without_svg_root_still_accepted(
        self, tmp_path, payload
    ):
        up = save(tmp_path, "note.txt", payload, ct="text/plain")
        assert up.filename.endswith(".txt")

    @pytest.mark.parametrize(
        "payload",
        [
            b"\xef\xbb\xbfhello world\n",
            b"<!-- a note -->\nplain text\n",
            b"<svgx/> not an svg root\n",
            b"# heading mentioning <svg> later in prose\n",
        ],
    )
    def test_non_svg_text_with_bom_or_comment_still_accepted(self, tmp_path, payload):
        up = save(tmp_path, "note.txt", payload, ct="text/plain")
        assert up.filename.endswith(".txt")

    def test_svg_behind_xml_declaration_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "a.txt", SVG_XML, ct="text/plain")


class TestPlainTextAllowlist:
    @pytest.mark.parametrize(
        "name,expected_ext",
        [
            ("a.txt", "txt"),
            ("a.md", "md"),
            ("a.log", "log"),
            ("a.json", "json"),
            ("a.csv", "csv"),
            ("a.yaml", "yaml"),
            ("a.yml", "yml"),
            ("a.toml", "toml"),
            ("a.diff", "diff"),
            ("a.patch", "patch"),
            ("a.py", "py"),
            ("a.ts", "ts"),
        ],
    )
    def test_allowlisted_extensions_accepted(self, tmp_path, name, expected_ext):
        up = save(tmp_path, name, TEXT)
        assert up.filename.endswith("." + expected_ext)
        assert up.mime.startswith("text/") or up.mime.startswith("application/")

    def test_content_type_alone_claims_txt(self, tmp_path):
        up = save(tmp_path, "blob", TEXT, ct="text/plain")
        assert up.filename.endswith(".txt") and up.mime == "text/plain"

    @pytest.mark.parametrize("name", ["a.exe", "a.svg", "a.bat", "a.sh二", "a.tar.gz2"])
    def test_disallowed_extensions_rejected(self, tmp_path, name):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, name, TEXT)

    def test_binary_named_txt_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "crash.log", ELF)

    def test_binary_named_csv_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "data.csv", ZIP)

    def test_riff_wave_named_txt_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "snd.txt", b"RIFF\x00\x00\x00\x00WAVEfmt ")

    def test_nul_byte_named_txt_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "a.txt", b"line one\x00line two\n")

    def test_invalid_utf8_named_txt_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "a.txt", b"caf\xe9 latin-1\n")

    def test_ansi_log_is_text(self, tmp_path):
        data = b"\x1b[31mERROR\x1b[0m boom\ttab\n"
        up = save(tmp_path, "a.log", data)
        assert up.filename.endswith(".log")


class TestHelpers:
    def test_ext_from_name(self):
        assert ext_from_name("photo.PNG") == "png"
        assert ext_from_name("archive.tar.gz") == "gz"
        assert ext_from_name(".gitignore") is None
        assert ext_from_name("noext") is None
        assert ext_from_name("trailing.") is None
        assert ext_from_name("bad name!.txt") == "txt"

    def test_ext_from_name_ignores_directory_part(self):
        # The extracted extension itself is always clean ([a-z0-9]+); the
        # rest of the name never reaches the filesystem.
        assert ext_from_name("a/b.txt") == "txt"

    def test_looks_like_text_contract(self):
        assert looks_like_text(TEXT) is True
        assert looks_like_text(b"") is True
        assert looks_like_text(b"\x00") is False
        assert looks_like_text(ELF) is False
        assert looks_like_text(b"tab\tlf\nvt\x0bff\x0ccr\r") is True


# ── S3: isolated storage, sanitized names, atomic 0600/0700 ─────────────────


class TestStorage:
    def test_uploads_dir_layout(self, tmp_path):
        assert uploads_dir(tmp_path) == tmp_path / "uploads"

    def test_dir_0700_file_0600(self, tmp_path):
        up = save(tmp_path, "a.txt", TEXT)
        assert stat.S_IMODE(up.path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(up.path.stat().st_mode) == 0o600

    def test_atomic_write_leaves_no_tmp(self, tmp_path):
        up = save(tmp_path, "a.txt", TEXT)
        leftovers = [p.name for p in up.path.parent.iterdir() if p.name.endswith(".tmp")]
        assert leftovers == []
        assert up.path.read_bytes() == TEXT

    def test_saved_upload_fields(self, tmp_path):
        data = PNG_MAGIC + b"payload"
        up = save(tmp_path, "x.png", data, now=1_700_000_000.0)
        assert isinstance(up, SavedUpload)
        assert up.path.parent == uploads_dir(tmp_path)
        assert up.mime == "image/png"
        assert up.size_bytes == len(data)
        assert up.created_at == 1_700_000_000.0
        assert re.fullmatch(r"[0-9a-f]{16}", up.sha256_prefix)
        assert up.sha256_prefix == hashlib.sha256(data).hexdigest()[:16]

    def test_filename_contract(self, tmp_path):
        up = save(tmp_path, "whatever.png", PNG_MAGIC, now=1_700_000_000.0)
        m = NAME_RE.fullmatch(up.filename)
        assert m is not None
        assert m.group("pane") == "pane"
        assert int(m.group("ts"), 36) == 1_700_000_000

    def test_hostile_pane_and_filename_contained(self, tmp_path):
        up = save(
            tmp_path,
            "../../etc/passwd",
            PNG_MAGIC + b"pad",
            pane="../../etc/passwd",
        )
        assert up.path.parent.resolve() == uploads_dir(tmp_path).resolve()
        m = NAME_RE.fullmatch(up.filename)
        assert m is not None
        assert "/" not in up.filename and "\\" not in up.filename
        assert "\x00" not in up.filename
        # The hostile filename never reaches the filesystem.
        assert not (uploads_dir(tmp_path) / "../../etc/passwd").exists()

    def test_pane_sanitized_strips_everything_else(self, tmp_path):
        up = save(tmp_path, "a.txt", TEXT, pane="mi panel/extraño!!")
        m = NAME_RE.fullmatch(up.filename)
        assert m is not None
        assert m.group("pane") == "mipanelextrao"

    def test_pane_fallback_and_32_char_cap(self, tmp_path):
        up = save(tmp_path, "a.txt", TEXT, pane="")
        assert up.filename.startswith("pane-")
        up2 = save(tmp_path, "a.txt", TEXT, pane="x" * 40)
        segment = up2.filename.split("-")[0]
        assert len(segment) == 32 and set(segment) == {"x"}

    def test_pane_null_byte_never_breaks_name(self, tmp_path):
        up = save(tmp_path, "a/b\x00c.png", PNG_MAGIC + b"pad", pane="a/b\x00c")
        m = NAME_RE.fullmatch(up.filename)
        assert m is not None and m.group("pane") == "abc"


# ── S4: empty and garbage rejected with typed errors ─────────────────────────


class TestRejectEmptyAndGarbage:
    def test_empty_bytes_rejected(self, tmp_path):
        with pytest.raises(UploadInvalidError):
            save(tmp_path, "a.txt", b"")

    def test_empty_stream_rejected(self, tmp_path):
        with pytest.raises(UploadInvalidError):
            save(tmp_path, "a.txt", iter(()))

    @pytest.mark.parametrize(
        "payload",
        [
            ELF,
            ZIP,
            bytes(random.Random(42).randbytes(512)),
            bytes(range(256)),
        ],
    )
    def test_binary_garbage_rejected(self, tmp_path, payload):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "blob.bin", payload)

    def test_garbage_with_text_name_rejected(self, tmp_path):
        with pytest.raises(UploadUnsupportedMediaError):
            save(tmp_path, "blob.txt", ZIP)

    def test_typed_error_http_status_mapping(self):
        assert UploadTooLargeError("x").http_status == 413
        assert UploadInvalidError("x").http_status == 400
        assert UploadUnsupportedMediaError("x").http_status == 415


# ── S5: TTL sweep ────────────────────────────────────────────────────────────


class TestSweepExpiredUploads:
    def test_default_ttl_is_48h(self):
        assert DEFAULT_TTL_S == 48 * 3600

    def _make(self, tmp_path, name, mtime):
        d = uploads_dir(tmp_path)
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text("x")
        os.utime(p, (mtime, mtime))
        return p

    def test_removes_old_keeps_fresh(self, tmp_path):
        now, ttl = 1_700_000_000.0, float(DEFAULT_TTL_S)
        old = self._make(tmp_path, "old.txt", now - ttl - 3600)
        fresh = self._make(tmp_path, "fresh.txt", now - 60)
        assert sweep_expired_uploads(uploads_dir(tmp_path), now=now) == 1
        assert not old.exists() and fresh.exists()

    def test_boundary_mtime_is_kept(self, tmp_path):
        now, ttl = 1_700_000_000.0, 3600.0
        edge = self._make(tmp_path, "edge.txt", now - ttl)  # mtime == now - ttl
        assert sweep_expired_uploads(uploads_dir(tmp_path), now=now, ttl_s=ttl) == 0
        assert edge.exists()

    def test_custom_ttl(self, tmp_path):
        now = 1_700_000_000.0
        p = self._make(tmp_path, "mid.txt", now - 100)
        assert sweep_expired_uploads(uploads_dir(tmp_path), now=now, ttl_s=50) == 1
        assert not p.exists()

    def test_missing_dir_is_graceful(self, tmp_path):
        assert sweep_expired_uploads(tmp_path / "nope", now=1_000.0) == 0

    def test_symlink_never_followed_and_target_untouched(self, tmp_path):
        outside = tmp_path / "keep.txt"
        outside.write_text("precious")
        d = uploads_dir(tmp_path)
        d.mkdir(parents=True)
        link = d / "link.log"
        link.symlink_to(outside)
        os.utime(link, (1.0, 1.0), follow_symlinks=False)
        assert sweep_expired_uploads(d, now=10_000.0, ttl_s=100) == 0
        assert link.is_symlink()  # skipped, not followed
        assert outside.read_text() == "precious"

    def test_subdirectories_ignored(self, tmp_path):
        d = uploads_dir(tmp_path)
        sub = d / "nested"
        sub.mkdir(parents=True)
        inner = sub / "old.txt"
        inner.write_text("x")
        os.utime(inner, (1.0, 1.0))
        assert sweep_expired_uploads(d, now=10_000.0, ttl_s=100) == 0
        assert inner.exists()

    def test_unlink_race_does_not_crash(self, tmp_path, monkeypatch):
        now = 1_700_000_000.0
        a = self._make(tmp_path, "a.txt", now - DEFAULT_TTL_S - 3600)
        b = self._make(tmp_path, "b.txt", now - DEFAULT_TTL_S - 3600)
        real_unlink = os.unlink
        attempted: list[str] = []

        def flaky_unlink(path, *args, **kwargs):
            attempted.append(os.fspath(path))
            if len(attempted) == 1:
                raise FileNotFoundError(path)  # vanished between stat and unlink
            return real_unlink(path, *args, **kwargs)

        monkeypatch.setattr(uploads.os, "unlink", flaky_unlink)
        assert sweep_expired_uploads(uploads_dir(tmp_path), now=now) == 1
        # Exactly one file was removed (no crash); the race loser — whichever
        # entry listdir yielded first — was skipped and still exists.
        survivors = [p.name for p in uploads_dir(tmp_path).iterdir()]
        assert sorted(survivors) in (["a.txt"], ["b.txt"])
        assert {a.name, b.name} - set(survivors)


# ── async save ───────────────────────────────────────────────────────────────


class TestAsyncSave:
    def test_save_upload_async_chunks(self, tmp_path):
        async def chunks():
            yield PNG_MAGIC
            yield b"rest-of-image"

        up = asyncio.run(
            save_upload_async(
                state_dir=tmp_path,
                pane_id="pane",
                filename="shot.png",
                content_type="image/png",
                content=chunks(),
            )
        )
        assert up.filename.endswith(".png")
        assert up.size_bytes == len(PNG_MAGIC) + len(b"rest-of-image")
        assert up.path.read_bytes() == PNG_MAGIC + b"rest-of-image"

    def test_save_upload_async_over_cap(self, tmp_path):
        async def chunks():
            yield b"\x89PNG\r\n\x1a\n"
            yield b"\x00" * (11 * MIB)

        with pytest.raises(UploadTooLargeError):
            asyncio.run(
                save_upload_async(
                    state_dir=tmp_path,
                    pane_id="pane",
                    filename="big.png",
                    content_type="image/png",
                    content=chunks(),
                )
            )

    def test_save_upload_async_accepts_sync_iterable(self, tmp_path):
        # Regression: Iterable[bytes] is annotated, so a plain list must work.
        up = asyncio.run(
            save_upload_async(
                state_dir=tmp_path,
                pane_id="pane",
                filename="a.txt",
                content_type="text/plain",
                content=[b"hello"],
            )
        )
        assert up.path.read_bytes() == b"hello"

    def test_save_upload_async_sync_generator_and_cap(self, tmp_path):
        def gen():
            yield b"hel"
            yield b"lo"

        up = asyncio.run(
            save_upload_async(
                state_dir=tmp_path,
                pane_id="pane",
                filename="a.txt",
                content=gen(),
            )
        )
        assert up.path.read_bytes() == b"hello"
        with pytest.raises(UploadTooLargeError):
            asyncio.run(
                save_upload_async(
                    state_dir=tmp_path,
                    pane_id="pane",
                    filename="a.txt",
                    content=[b"hel", b"lo!"],
                    max_bytes=5,
                )
            )

    def test_read_bounded_async_accepts_sync_iterable(self):
        assert asyncio.run(read_bounded_async([b"a", b"b"], 10)) == b"ab"

    def test_save_upload_async_accepts_plain_bytes(self, tmp_path):
        up = asyncio.run(
            save_upload_async(
                state_dir=tmp_path,
                pane_id="pane",
                filename="a.txt",
                content_type="text/plain",
                content=TEXT,
            )
        )
        assert up.size_bytes == len(TEXT)


# ── env knob wired through save ──────────────────────────────────────────────


class TestCapKnobThroughSave:
    def test_save_respects_explicit_max_bytes(self, tmp_path):
        with pytest.raises(UploadTooLargeError):
            save(tmp_path, "a.txt", b"x" * 100, max_bytes=50)

    def test_save_uses_env_knob(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HERDR_BRAIN_MAX_UPLOAD_MB", "1")
        with pytest.raises(UploadTooLargeError):
            save(tmp_path, "a.txt", b"x" * (1 * MIB + 1))
        up = save(tmp_path, "a.txt", b"x" * MIB)
        assert up.size_bytes == MIB
