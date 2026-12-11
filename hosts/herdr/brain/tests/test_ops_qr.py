"""PN-03: the stdlib-only QR encoder behind `herdr-brain qr`.

Four independent kinds of proof:

* Golden matrices pinned under ``tests/fixtures/qr/`` — generated once
  with segno (an INDEPENDENT encoder) and compared cell by cell. The
  tests themselves use only the standard library and the pinned
  fixtures. Every golden payload exactly fills its symbol: whenever a
  symbol needs at least one pad codeword, segno 1.6.6 writes 0x00
  where ISO/IEC 18004 7.4.10 mandates 11101100, so only full symbols
  can match a conformant encoder (the generator says so too).
* Published vectors (Thonky's QR Code tutorial, the 5-Q example): the
  padding, the Reed-Solomon check symbols, the split into uneven
  blocks and their interleaving, and the remainder bits of every
  version.
* Structural invariants read off the encoder's own output: size for
  the version, finder patterns and their separators, timing patterns,
  format information (valid BCH, both copies agree, the fixture's
  mask), the always-dark module, version information from version 7
  on, and the function/data module budget of every version.
* A pure-Python round trip: encode a URL, decode the matrix back
  (format info -> unmask -> zigzag read -> de-interleave -> byte-mode
  parse) for short and long URLs, including higher-version ones — and
  the same through the terminal renderer.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from herdr_brain import ops_qr

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "qr"
FIXTURES = sorted(FIXTURE_DIR.glob("*.json"))
HIGH_VERSION_FIXTURES = [
    path
    for path in FIXTURES
    if json.loads(path.read_text(encoding="utf-8"))["version"] >= 7
]

EC_BY_FORMAT_BITS = {bits: level for level, bits in ops_qr.EC_FORMAT_BITS.items()}

# A tiny URL, a short one, longer ones, one that needs version 8 (the
# first uneven-block version at level M) and one that needs version 10
# (16-bit character count) — all round-tripped through the decoder.
ROUND_TRIP_URLS = [
    "https://a.io/x",
    "https://node.tail.ts.net/",
    "https://herdr-brain-7f3a2b.tail1234.ts.net:8443/",
    "https://herdr-brain-very-long-machine-name-abcdef123456"
    ".tailnet-name-here.ts.net:8443/?pane_id=abc123",
    "https://herdr-brain-very-long-machine-name-abcdef123456"
    ".tailnet-a-very-long-tailnet-name-here.ts.net:8443/"
    "?pane_id=abc123def456&session=xyz789",
    "https://node.tail.ts.net/?q=" + "x" * 153,
    "https://node.tail.ts.net/?q=\u00f1and\u00fa",
]


def _stem(path: Path) -> str:
    return path.stem


def _fixture(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _pinned(fx: dict) -> list[list[bool]]:
    return [[char == "1" for char in row] for row in fx["matrix"]]


def _encoded(path: Path) -> tuple[dict, list[list[bool]]]:
    """The fixture and the matrix THIS encoder builds for its URL."""
    fx = _fixture(path)
    matrix = ops_qr.encode_matrix(fx["url"], ec_level=fx["ec_level"].upper())
    return fx, matrix


# ── golden matrices (independent encoder, pinned once) ──────────────────────


class TestGoldenMatrices:
    def test_at_least_two_goldens_are_pinned(self):
        assert len(FIXTURES) >= 2

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_each_fixture_is_a_well_formed_square(self, path):
        fx = _fixture(path)
        assert fx["generator"].startswith("segno")
        assert fx["ec_level"] in {"l", "m", "q", "h"}
        assert fx["url"]
        size = 4 * fx["version"] + 17
        assert len(fx["matrix"]) == size
        assert all(len(row) == size and set(row) <= {"0", "1"} for row in fx["matrix"])

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_matches_the_independent_encoder_cell_by_cell(self, path):
        fx, matrix = _encoded(path)
        assert matrix == _pinned(fx)

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_picks_the_same_version_and_mask_as_the_independent_encoder(self, path):
        fx, matrix = _encoded(path)
        assert len(matrix) == 4 * fx["version"] + 17
        assert _format_information(matrix) & 0b111 == fx["mask"]


# ── structural invariants ───────────────────────────────────────────────────


def _sub(matrix: list[list[bool]], top: int, left: int, n: int) -> list[list[bool]]:
    return [[matrix[top + r][left + c] for c in range(n)] for r in range(n)]


def _is_finder(sub7: list[list[bool]]) -> bool:
    return all(
        sub7[r][c] == (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
        for r in range(7)
        for c in range(7)
    )


class TestStructuralInvariants:
    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_size_matches_the_version(self, path):
        fx, matrix = _encoded(path)
        assert len(matrix) == 4 * fx["version"] + 17
        assert all(len(row) == len(matrix) for row in matrix)

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_finder_patterns_in_three_corners(self, path):
        _, matrix = _encoded(path)
        size = len(matrix)
        assert _is_finder(_sub(matrix, 0, 0, 7))
        assert _is_finder(_sub(matrix, 0, size - 7, 7))
        assert _is_finder(_sub(matrix, size - 7, 0, 7))

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_separators_around_finders_are_light(self, path):
        _, matrix = _encoded(path)
        size = len(matrix)
        for i in range(8):
            assert not matrix[7][i]  # under the top-left finder
            assert not matrix[i][7]  # right of the top-left finder
            assert not matrix[7][size - 1 - i]  # under the top-right finder
            assert not matrix[i][size - 8]  # left of the top-right finder
            assert not matrix[size - 8][i]  # above the bottom-left finder
            assert not matrix[size - 1 - i][7]  # right of the bottom-left finder

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_timing_patterns_alternate(self, path):
        _, matrix = _encoded(path)
        size = len(matrix)
        for i in range(8, size - 8):
            assert matrix[6][i] == (i % 2 == 0)
            assert matrix[i][6] == (i % 2 == 0)

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_the_module_next_to_the_bottom_left_finder_is_always_dark(self, path):
        _, matrix = _encoded(path)
        assert matrix[len(matrix) - 8][8] is True

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_format_information_is_valid_and_its_copies_agree(self, path):
        fx, matrix = _encoded(path)
        first = _read_format_first_copy(matrix)
        second = _read_format_second_copy(matrix)
        assert first == second
        value = first ^ 0x5412  # undo the standard mask pattern
        # BCH(15,5): the codeword divides by the generator 0x537.
        assert _remainder(value, 15, 0x537) == 0
        assert value >> 15 == 0
        data = value >> 10  # two level bits, then three mask bits
        assert EC_BY_FORMAT_BITS[data >> 3] == fx["ec_level"].upper()
        assert data & 0b111 == fx["mask"]

    def test_a_golden_pins_a_version_of_seven_or_more(self):
        assert HIGH_VERSION_FIXTURES

    @pytest.mark.parametrize("path", HIGH_VERSION_FIXTURES, ids=_stem)
    def test_version_information_from_version_seven_on(self, path):
        fx, matrix = _encoded(path)
        bits = _read_version_info(matrix)
        assert bits >> 12 == fx["version"]
        # BCH(18,6): the codeword divides by the generator 0x1F25.
        assert _remainder(bits, 18, 0x1F25) == 0

    def test_version_information_is_reserved_only_from_version_seven_on(self):
        size = 4 * 2 + 17
        early = ops_qr.function_map(2)
        for r in range(6):
            for c in range(size - 11, size - 8):
                assert (r, c) not in early
                assert (c, r) not in early
        size = 4 * 8 + 17
        late = ops_qr.function_map(8)
        for i in range(18):
            a = size - 11 + i % 3
            assert (i // 3, a) in late
            assert (a, i // 3) in late

    @pytest.mark.parametrize("version", range(1, 41))
    def test_function_modules_leave_exactly_the_raw_data_modules(self, version):
        # Two independent derivations of the data-area size: drawing the
        # function patterns, and the closed-form module count.
        size = 4 * version + 17
        reserved = len(ops_qr.function_map(version))
        assert size * size - reserved == ops_qr.raw_module_count(version)

    def test_reed_solomon_agrees_with_two_other_encoders(self):
        # The data codewords of the tiny golden URL (1-M) and the ten
        # check symbols that both segno (its tables and division loop)
        # and Nayuki's QR-Code-generator compute for them.
        data = [64, 230, 135, 71, 71, 7, 51, 162, 242, 246, 18, 230, 150, 242, 247, 128]
        assert ops_qr._rs_remainder(data, 10) == [
            239, 16, 66, 162, 214, 114, 39, 97, 245, 92,
        ]


class TestPublishedVectors:
    """The 5-Q example of Thonky's QR Code tutorial ("Structure Final
    Message"), which follows ISO/IEC 18004 7.6 and 7.4.10. It pins the
    padding, the Reed-Solomon check symbols, the split into uneven
    blocks and their interleaving — independently of the encoder the
    golden matrices come from (whose pad codewords are not the
    standard's, see tests/fixtures/qr).
    """

    # Two blocks of 15 and two of 16 data codewords, 18 check symbols each.
    BLOCKS = [
        ([67, 85, 70, 134, 87, 38, 85, 194, 119, 50, 6, 18, 6, 103, 38],
         [213, 199, 11, 45, 115, 247, 241, 223, 229, 248, 154, 117, 154, 111, 86, 161, 111, 39]),
        ([246, 246, 66, 7, 118, 134, 242, 7, 38, 86, 22, 198, 199, 146, 6],
         [87, 204, 96, 60, 202, 182, 124, 157, 200, 134, 27, 129, 209, 17, 163, 163, 120, 133]),
        ([182, 230, 247, 119, 50, 7, 118, 134, 87, 38, 82, 6, 134, 151, 50, 7],
         [148, 116, 177, 212, 76, 133, 75, 242, 238, 76, 195, 230, 189, 10, 108, 240, 192, 141]),
        ([70, 247, 118, 86, 194, 6, 151, 50, 224, 236, 17, 236, 17, 236, 17, 236],
         [140, 100, 250, 247, 108, 131, 37, 104, 253, 113, 111, 235, 197, 83, 6, 205, 89, 74]),
    ]
    # The published final message: data codewords column by column across
    # the blocks, then the check symbols the same way.
    FINAL_MESSAGE = [
        67, 246, 182, 70, 85, 246, 230, 247, 70, 66, 247, 118, 134, 7, 119, 86,
        87, 118, 50, 194, 38, 134, 7, 6, 85, 242, 118, 151, 194, 7, 134, 50,
        119, 38, 87, 224, 50, 86, 38, 236, 6, 22, 82, 17, 18, 198, 6, 236, 6,
        199, 134, 17, 103, 146, 151, 236, 38, 6, 50, 17, 7, 236,
        213, 87, 148, 140, 199, 204, 116, 100, 11, 96, 177, 250, 45, 60, 212, 247,
        115, 202, 76, 108, 247, 182, 133, 131, 241, 124, 75, 37, 223, 157, 242, 104,
        229, 200, 238, 253, 248, 134, 76, 113, 154, 27, 195, 111, 117, 129, 230, 235,
        154, 209, 189, 197, 111, 17, 10, 83, 86, 163, 108, 6, 161, 163, 240, 205,
        111, 120, 192, 89, 39, 133, 141, 74,
    ]

    @pytest.mark.parametrize("index", range(4))
    def test_check_symbols_of_each_block(self, index):
        data, ecc = self.BLOCKS[index]
        assert ops_qr._rs_remainder(data, 18) == ecc

    def test_blocks_are_split_and_interleaved_as_published(self):
        data = [codeword for block, _ in self.BLOCKS for codeword in block]
        assert ops_qr._Symbol(5, "Q").codewords(data) == self.FINAL_MESSAGE

    def test_pad_codewords_alternate_starting_with_the_first_one(self):
        # Byte mode "ab" in 1-M, by hand from ISO/IEC 18004 7.4.8-7.4.10:
        # 0100 00000010 01100001 01100010 0000 (mode, count, the two
        # bytes, the 4-bit terminator) reads 0x40 0x26 0x16 0x20, then
        # pad codewords 11101100 and 00010001 alternately. (The
        # published example pads the same way: its last block ends
        # ...11100000 11101100 00010001 11101100 00010001 11101100
        # 00010001 11101100.)
        expected = [0x40, 0x26, 0x16, 0x20] + [0xEC, 0x11] * 6
        assert ops_qr._data_codewords(b"ab", 1, "M") == expected

    def test_a_full_symbol_gets_no_pad_codeword(self):
        codewords = ops_qr._data_codewords(b"https://a.io/x", 1, "M")
        assert len(codewords) == 16
        assert codewords[15] == 0x80  # the low nibble of "x", then the terminator

    @pytest.mark.parametrize(
        "versions, remainder",
        [
            ((1,), 0),
            (range(2, 7), 7),
            (range(7, 14), 0),
            (range(14, 21), 3),
            (range(21, 28), 4),
            (range(28, 35), 3),
            (range(35, 41), 0),
        ],
    )
    def test_remainder_bits_match_the_published_table(self, versions, remainder):
        for version in versions:
            assert ops_qr.raw_module_count(version) % 8 == remainder


def _remainder(value: int, width: int, generator: int) -> int:
    """Remainder of the ``width``-bit ``value`` over ``generator``."""
    degree = generator.bit_length() - 1
    rem = 0
    for i in range(width - 1, -1, -1):
        rem = (rem << 1) | ((value >> i) & 1)
        if rem >> degree & 1:
            rem ^= generator
    return rem


def _read_format_first_copy(matrix: list[list[bool]]) -> int:
    bits = 0
    for i in range(6):
        bits |= int(matrix[i][8]) << i
    bits |= int(matrix[7][8]) << 6
    bits |= int(matrix[8][8]) << 7
    bits |= int(matrix[8][7]) << 8
    for i in range(9, 15):
        bits |= int(matrix[8][14 - i]) << i
    return bits


def _read_format_second_copy(matrix: list[list[bool]]) -> int:
    size = len(matrix)
    bits = 0
    for i in range(8):
        bits |= int(matrix[8][size - 1 - i]) << i
    for i in range(8, 15):
        bits |= int(matrix[size - 15 + i][8]) << i
    return bits


def _format_information(matrix: list[list[bool]]) -> int:
    """The five data bits the format information carries: two for the
    error-correction level, then three for the mask."""
    return (_read_format_second_copy(matrix) ^ 0x5412) >> 10


def _read_version_info(matrix: list[list[bool]]) -> int:
    size = len(matrix)
    bits = 0
    for i in range(18):
        a = size - 11 + i % 3
        b = i // 3
        assert matrix[b][a] == matrix[a][b]  # the two copies agree
        bits |= int(matrix[b][a]) << i
    return bits


# ── version selection ───────────────────────────────────────────────────────


class TestVersionSelection:
    @pytest.mark.parametrize(
        "length, version",
        [
            (14, 1),  # level M: version 1 holds 14 bytes, not 15
            (15, 2),
            (180, 9),  # the last version with an 8-bit character count
            (181, 10),  # the first with a 16-bit one
        ],
    )
    def test_the_smallest_version_that_fits_is_chosen(self, length, version):
        url = "https://a.io/" + "x" * (length - 13)
        assert len(url) == length
        matrix = ops_qr.encode_matrix(url)
        assert len(matrix) == 4 * version + 17

    @pytest.mark.parametrize("level, capacity", [("L", 2953), ("M", 2331), ("Q", 1663), ("H", 1273)])
    def test_the_largest_symbol_holds_the_published_byte_capacity(self, level, capacity):
        prefix = "https://node.tail.ts.net/"
        fits = prefix + "x" * (capacity - len(prefix))
        assert len(ops_qr.encode_matrix(fits, ec_level=level)) == 177
        with pytest.raises(ValueError):
            ops_qr.encode_matrix(fits + "x", ec_level=level)

    def test_an_unknown_error_correction_level_is_refused(self):
        with pytest.raises(ValueError):
            ops_qr.encode_matrix("https://node.tail.ts.net/", ec_level="X")


# ── pure-Python round trip (encode -> decode -> same URL) ───────────────────


class TestRoundTrip:
    @pytest.mark.parametrize("url", ROUND_TRIP_URLS)
    def test_encode_then_decode_returns_the_url(self, url):
        matrix = ops_qr.encode_matrix(url)
        assert decode_qr(matrix) == url

    def test_a_long_url_needs_a_higher_version_than_a_short_one(self):
        short = len(ops_qr.encode_matrix(ROUND_TRIP_URLS[0]))
        long = len(ops_qr.encode_matrix(ROUND_TRIP_URLS[4]))
        assert (short, long) == (21, 49)


def decode_qr(matrix: list[list[bool]]) -> str:
    """Decodes a byte-mode QR matrix (no error correction is needed:
    the matrix carries no errors). Everything the decoder needs it
    reads from the matrix itself: size, format information, mask.
    Shared with ``tests/test_cutover.py``, which decodes what the verb
    prints."""
    size = len(matrix)
    version = (size - 17) // 4
    function = ops_qr.function_map(version)

    fmt_data = _read_format_second_copy(matrix) ^ 0x5412
    mask = fmt_data >> 10 & 0b111
    level = EC_BY_FORMAT_BITS[fmt_data >> 13 & 0b11]

    # Unmask the data area and read the codewords in zigzag order.
    raw_bits = ops_qr.raw_module_count(version)
    raw_cw = raw_bits // 8
    bits: list[int] = []
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1  # the timing column is never part of a pair
        upward = (right + 1) & 2 == 0
        for vert in range(size):
            row = (size - 1 - vert) if upward else vert
            for col in (right, right - 1):
                if (row, col) in function:
                    continue
                dark = matrix[row][col] ^ ops_qr.mask_flips(mask, row, col)
                bits.append(int(dark))
    assert len(bits) == raw_bits
    assert not any(bits[raw_cw * 8 :])  # the remainder bits stay light
    codewords = [
        int("".join(map(str, bits[i : i + 8])), 2)
        for i in range(0, raw_cw * 8, 8)
    ]

    # Undo the interleaving: data codewords column by column across the
    # blocks, then the error-correction codewords.
    num_blocks, ecc_len = ops_qr.ec_block_params(version, level)
    num_short = num_blocks - raw_cw % num_blocks
    short_len = raw_cw // num_blocks
    data_lens = [
        short_len - ecc_len + (0 if i < num_short else 1)
        for i in range(num_blocks)
    ]
    blocks: list[list[int]] = [[] for _ in range(num_blocks)]
    index = 0
    for i in range(max(data_lens)):
        for b, data_len in enumerate(data_lens):
            if i < data_len:
                blocks[b].append(codewords[index])
                index += 1
    assert index == sum(data_lens)

    # Parse the byte-mode payload: 4-bit mode, 8/16-bit count, the bytes.
    stream = [bit for block in blocks for byte in block for bit in _bits_of(byte)]
    assert stream[0:4] == [0, 1, 0, 0]
    count_bits = 8 if version < 10 else 16
    count = int("".join(map(str, stream[4 : 4 + count_bits])), 2)
    payload = bytearray()
    for i in range(count):
        start = 4 + count_bits + i * 8
        payload.append(int("".join(map(str, stream[start : start + 8])), 2))
    # Everything after the payload is the terminator and the pad codewords.
    return payload.decode("utf-8")


def _bits_of(byte: int) -> list[int]:
    return [(byte >> (7 - i)) & 1 for i in range(8)]


# ── terminal renderer ───────────────────────────────────────────────────────

COLOR_PREFIX, COLOR_SUFFIX = "\x1b[30;107m", "\x1b[0m"


class TestRenderer:
    @pytest.mark.parametrize(
        "matrix, expected",
        [
            ([[True], [False]], "\u2580"),  # dark over light: upper half
            ([[False], [True]], "\u2584"),  # light over dark: lower half
            ([[True], [True]], "\u2588"),  # dark over dark: full block
            ([[False], [False]], " "),  # light over light
        ],
    )
    def test_each_row_pairing_maps_to_one_half_height_character(self, matrix, expected):
        assert ops_qr.render_terminal(matrix, quiet_zone=0) == expected

    def test_quiet_zone_is_four_light_modules_on_every_side(self):
        _, matrix = _encoded(FIXTURE_DIR / "short.json")
        lines = ops_qr.render_terminal(matrix).split("\n")
        width = len(matrix) + 8
        assert all(len(line) == width for line in lines)
        assert len(lines) == (len(matrix) + 8 + 1) // 2
        assert lines[0].strip() == "" and lines[1].strip() == ""
        assert lines[-1].strip() == "" and lines[-2].strip() == ""
        assert all(line[:4] == "    " and line[-4:] == "    " for line in lines)

    def test_a_four_module_quiet_zone_is_the_default(self):
        matrix = [[True]]
        assert ops_qr.render_terminal(matrix) == ops_qr.render_terminal(matrix, quiet_zone=4)

    @pytest.mark.parametrize("path", FIXTURES, ids=_stem)
    def test_rendered_text_decodes_back_to_the_url(self, path):
        fx, matrix = _encoded(path)
        text = ops_qr.render_terminal(matrix)
        assert parse_rendered(text, len(matrix)) == matrix
        assert decode_qr(parse_rendered(text, len(matrix))) == fx["url"]

    def test_only_half_height_block_characters(self):
        _, matrix = _encoded(FIXTURE_DIR / "medium.json")
        assert set(ops_qr.render_terminal(matrix)) <= {"\u2580", "\u2584", "\u2588", " ", "\n"}

    def test_colors_wrap_every_line_black_on_white(self):
        matrix = [[True, False], [False, True]]
        text = ops_qr.render_terminal(matrix, quiet_zone=0, colors=True)
        assert text == f"{COLOR_PREFIX}\u2580\u2584{COLOR_SUFFIX}"

    def test_colors_do_not_change_the_modules(self):
        _, matrix = _encoded(FIXTURE_DIR / "short.json")
        plain = ops_qr.render_terminal(matrix)
        colored = ops_qr.render_terminal(matrix, colors=True)
        assert colored.split("\n") == [
            f"{COLOR_PREFIX}{line}{COLOR_SUFFIX}" for line in plain.split("\n")
        ]

    def test_plain_render_has_no_escape_codes(self):
        _, matrix = _encoded(FIXTURE_DIR / "short.json")
        assert "\x1b" not in ops_qr.render_terminal(matrix)


def parse_rendered(text: str, size: int) -> list[list[bool]]:
    """The module matrix behind a rendering (default four-module quiet
    zone), with or without the black-on-white color wrapper."""
    rows: list[list[bool]] = []
    for line in text.split("\n"):
        line = line.removeprefix(COLOR_PREFIX).removesuffix(COLOR_SUFFIX)
        assert len(line) == size + 8
        top: list[bool] = []
        bottom: list[bool] = []
        for char in line[4:-4]:
            top.append(char in ("\u2580", "\u2588"))
            bottom.append(char in ("\u2584", "\u2588"))
            assert char in ("\u2580", "\u2584", "\u2588", " ")
        rows += [top, bottom]
    assert len(rows) == size + 9  # the lone last quiet row is padded light
    return rows[4:-5]
