"""Terminal QR for ``herdr-brain qr`` (PN-03).

A dependency-free QR Code encoder (ISO/IEC 18004, Model 2) — byte
mode, versions 1-40, the four error-correction levels, automatic
version and mask selection — plus a renderer that prints the module
matrix with half-height block characters, so a phone camera reads it
straight off the terminal. The brain stays stdlib-only: this module
is the QR encoder (no ``qrencode``, no third-party package).

Coordinates are ``(row, col)`` with ``(0, 0)`` at the top-left corner;
``True`` is a dark module.
"""

from __future__ import annotations

import functools
import itertools
from typing import Callable, Sequence

MIN_VERSION = 1
MAX_VERSION = 40
DEFAULT_EC_LEVEL = "M"
DEFAULT_QUIET_ZONE = 4

# Format-information bits of each error-correction level.
EC_FORMAT_BITS = {"L": 0b01, "M": 0b00, "Q": 0b11, "H": 0b10}

# Error-correction codewords per block, and number of blocks, for each
# level and version (one row per level, indexed by ``version - 1``;
# the line breaks fall on version decades).
_ECC_PER_BLOCK = {
    "L": ( 7, 10, 15, 20, 26, 18, 20, 24, 30, 18,
          20, 24, 26, 30, 22, 24, 28, 30, 28, 28,
          28, 28, 30, 30, 26, 28, 30, 30, 30, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "M": (10, 16, 26, 18, 24, 16, 18, 22, 22, 26,
          30, 22, 22, 24, 24, 28, 28, 26, 26, 26,
          26, 28, 28, 28, 28, 28, 28, 28, 28, 28,
          28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    "Q": (13, 22, 18, 26, 18, 24, 18, 22, 20, 24,
          28, 26, 24, 20, 30, 24, 28, 28, 26, 30,
          28, 30, 30, 30, 30, 28, 30, 30, 30, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "H": (17, 28, 22, 16, 22, 28, 26, 26, 24, 28,
          24, 28, 22, 24, 24, 30, 28, 28, 26, 28,
          30, 24, 30, 30, 30, 30, 30, 30, 30, 30,
          30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
}
_BLOCKS = {
    "L": ( 1,  1,  1,  1,  1,  2,  2,  2,  2,  4,
           4,  4,  4,  4,  6,  6,  6,  6,  7,  8,
           8,  9,  9, 10, 12, 12, 12, 13, 14, 15,
          16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    "M": ( 1,  1,  1,  2,  2,  4,  4,  4,  5,  5,
           5,  8,  9,  9, 10, 10, 11, 13, 14, 16,
          17, 17, 18, 20, 21, 23, 25, 26, 28, 29,
          31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    "Q": ( 1,  1,  2,  2,  4,  4,  6,  6,  8,  8,
           8, 10, 12, 16, 12, 17, 16, 18, 21, 20,
          23, 23, 25, 27, 29, 34, 34, 35, 38, 40,
          43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    "H": ( 1,  1,  2,  4,  4,  4,  5,  6,  8,  8,
          11, 11, 16, 16, 18, 16, 19, 21, 25, 25,
          25, 34, 30, 32, 35, 37, 40, 42, 45, 48,
          51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
}

# The eight mask patterns: where the predicate holds, the data module
# is inverted.
_MASK_PREDICATES: tuple[Callable[[int, int], bool], ...] = (
    lambda row, col: (row + col) % 2 == 0,
    lambda row, col: row % 2 == 0,
    lambda row, col: col % 3 == 0,
    lambda row, col: (row + col) % 3 == 0,
    lambda row, col: (row // 2 + col // 3) % 2 == 0,
    lambda row, col: (row * col) % 2 + (row * col) % 3 == 0,
    lambda row, col: ((row * col) % 2 + (row * col) % 3) % 2 == 0,
    lambda row, col: ((row + col) % 2 + (row * col) % 3) % 2 == 0,
)

# Terminal rendering: two module rows per text row.
_UPPER_HALF = "\u2580"  # dark above, light below
_LOWER_HALF = "\u2584"  # light above, dark below
_FULL_BLOCK = "\u2588"
_LIGHT = " "

# The finder-like pattern of penalty rule N3, as a row of modules.
_N3_PATTERN = bytes((1, 0, 1, 1, 1, 0, 1))

# Black modules on a white background, whatever the terminal theme.
_COLOR_ON = "\x1b[30;107m"
_COLOR_OFF = "\x1b[0m"


# ── symbol geometry ─────────────────────────────────────────────────────────


def _check_version(version: int) -> None:
    if not MIN_VERSION <= version <= MAX_VERSION:
        raise ValueError(f"QR version out of range: {version}")


def _check_level(ec_level: str) -> str:
    """The level as its upper-case letter, or ``ValueError``."""
    level = str(ec_level).strip().upper()
    if level not in EC_FORMAT_BITS:
        raise ValueError(
            f"unknown error-correction level: {ec_level!r} (use L, M, Q or H)"
        )
    return level


def raw_module_count(version: int) -> int:
    """Modules available to the data and error-correction codewords of a
    symbol (remainder bits included): the closed form of the standard's
    module table."""
    _check_version(version)
    result = (16 * version + 128) * version + 64
    if version >= 2:
        alignment = version // 7 + 2  # alignment patterns per axis
        result -= (25 * alignment - 10) * alignment - 55
        if version >= 7:
            result -= 36  # the two version-information blocks
    return result


def ec_block_params(version: int, ec_level: str = DEFAULT_EC_LEVEL) -> tuple[int, int]:
    """``(number of error-correction blocks, check codewords per block)``."""
    level = _check_level(ec_level)
    _check_version(version)
    return _BLOCKS[level][version - 1], _ECC_PER_BLOCK[level][version - 1]


def data_codeword_count(version: int, ec_level: str = DEFAULT_EC_LEVEL) -> int:
    blocks, ecc_len = ec_block_params(version, ec_level)
    return raw_module_count(version) // 8 - blocks * ecc_len


def byte_capacity(version: int, ec_level: str = DEFAULT_EC_LEVEL) -> int:
    """How many UTF-8 bytes of byte-mode data the symbol holds."""
    count_bits = 8 if version < 10 else 16
    return data_codeword_count(version, ec_level) - (4 + count_bits + 7) // 8


def _select_version(data_len: int, ec_level: str) -> int:
    for version in range(MIN_VERSION, MAX_VERSION + 1):
        if data_len <= byte_capacity(version, ec_level):
            return version
    raise ValueError(
        f"{data_len} bytes do not fit a QR code at level {ec_level} "
        f"(at most {byte_capacity(MAX_VERSION, ec_level)})"
    )


def mask_flips(mask: int, row: int, col: int) -> bool:
    """Whether ``mask`` (0-7) inverts the data module at ``(row, col)``."""
    if not 0 <= mask <= 7:
        raise ValueError(f"mask out of range: {mask}")
    return _MASK_PREDICATES[mask](row, col)


# ── Reed-Solomon over GF(2^8) ───────────────────────────────────────────────


def _build_gf_tables() -> tuple[list[int], list[int]]:
    """Exponent and logarithm tables of GF(2^8) modulo 0x11D, with 2 as
    the generator element."""
    exp = [0] * 510
    log = [0] * 256
    value = 1
    for power in range(255):
        exp[power] = value
        log[value] = power
        value <<= 1
        if value & 0x100:
            value ^= 0x11D
    for power in range(255, 510):
        exp[power] = exp[power - 255]
    return exp, log


_GF_EXP, _GF_LOG = _build_gf_tables()


def _gf_multiply(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


@functools.lru_cache(maxsize=None)
def _rs_generator(degree: int) -> tuple[int, ...]:
    """The generator polynomial for ``degree`` check symbols:
    (x - 2^0)(x - 2^1)...(x - 2^(degree-1)), highest power first."""
    poly = [1]
    root = 1
    for _ in range(degree):
        scaled = [0] + [_gf_multiply(coef, root) for coef in poly]
        poly = [a ^ b for a, b in zip(poly + [0], scaled, strict=True)]
        root = _gf_multiply(root, 2)
    return tuple(poly)


def _rs_remainder(data: Sequence[int], degree: int) -> list[int]:
    """The ``degree`` Reed-Solomon check symbols of the codewords ``data``."""
    generator = _rs_generator(degree)
    remainder = [0] * degree
    for byte in data:
        factor = byte ^ remainder[0]
        remainder = remainder[1:] + [0]
        for i in range(degree):
            remainder[i] ^= _gf_multiply(generator[i + 1], factor)
    return remainder


# ── the bit stream ──────────────────────────────────────────────────────────


def _data_codewords(data: bytes, version: int, ec_level: str) -> list[int]:
    """The byte-mode bit stream as codewords: mode indicator, character
    count, the UTF-8 bytes, the terminator, then the two pad codewords
    alternating (ISO/IEC 18004 7.4.8-7.4.10)."""
    count_bits = 8 if version < 10 else 16
    capacity_bits = data_codeword_count(version, ec_level) * 8
    stream = 0b0100 << count_bits | len(data)  # byte mode, character count
    used = 4 + count_bits
    for byte in data:
        stream = stream << 8 | byte
        used += 8
    terminator = min(4, capacity_bits - used)  # at most four light bits
    boundary_pad = -((used + terminator) % 8)  # up to a codeword boundary
    stream <<= terminator + boundary_pad
    used = (used + terminator) // 8
    codewords = bytearray(stream.to_bytes(used, "big"))
    missing = capacity_bits // 8 - used
    padding = bytes((0xEC, 0x11)) * ((missing + 1) // 2)
    codewords += padding[:missing]
    return list(codewords)


# ── the symbol ──────────────────────────────────────────────────────────────


class _Symbol:
    """One QR symbol under construction, for a fixed version and level."""

    def __init__(self, version: int, ec_level: str) -> None:
        self.version = version
        self.ec_level = ec_level
        self.size = 4 * version + 17
        self.modules = [[False] * self.size for _ in range(self.size)]
        self.is_function = [[False] * self.size for _ in range(self.size)]

    # -- function patterns ---------------------------------------------------

    def _set_function(self, row: int, col: int, dark: bool) -> None:
        self.modules[row][col] = dark
        self.is_function[row][col] = True

    def draw_function_patterns(self) -> None:
        """Draws the timing, finder and alignment patterns, and reserves
        the format and version information. Those stay light until the
        mask is chosen, so that every mask is scored on the same
        function modules."""
        for i in range(self.size):  # timing patterns: dark on even indexes
            self._set_function(6, i, i % 2 == 0)
            self._set_function(i, 6, i % 2 == 0)
        self._draw_finder(3, 3)
        self._draw_finder(3, self.size - 4)
        self._draw_finder(self.size - 4, 3)
        positions = self._alignment_positions()
        last = len(positions) - 1
        for i, col in enumerate(positions):
            for j, row in enumerate(positions):
                if (i, j) not in ((0, 0), (0, last), (last, 0)):
                    self._draw_alignment(row, col)
        reserved = self._format_cells() + self._version_cells()
        for row, col in reserved + [(self.size - 8, 8)]:
            self._set_function(row, col, False)

    def _draw_finder(self, row: int, col: int) -> None:
        """A 7x7 finder pattern plus its one-module light separator."""
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                r, c = row + dy, col + dx
                if 0 <= r < self.size and 0 <= c < self.size:
                    self._set_function(r, c, max(abs(dx), abs(dy)) not in (2, 4))

    def _draw_alignment(self, row: int, col: int) -> None:
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                self._set_function(row + dy, col + dx, max(abs(dx), abs(dy)) != 1)

    def _alignment_positions(self) -> list[int]:
        if self.version == 1:
            return []
        count = self.version // 7 + 2
        step = (self.version * 8 + count * 3 + 5) // (count * 4 - 4) * 2
        return list(
            reversed([self.size - 7 - i * step for i in range(count - 1)] + [6])
        )

    def _format_cells(self) -> list[tuple[int, int]]:
        """Both copies of the fifteen format modules, in bit order (bit 0
        first): around the top-left finder, then under the top-right one
        and beside the bottom-left one."""
        size = self.size
        first = [(0, 8), (1, 8), (2, 8), (3, 8), (4, 8), (5, 8), (7, 8), (8, 8),
                 (8, 7), (8, 5), (8, 4), (8, 3), (8, 2), (8, 1), (8, 0)]
        second = [(8, size - 1 - i) for i in range(8)]
        second += [(size - 15 + i, 8) for i in range(8, 15)]
        return first + second

    def _version_cells(self) -> list[tuple[int, int]]:
        """Both copies of the eighteen version modules (version 7 and up),
        in bit order: beside the top-right finder, then above the
        bottom-left one."""
        if self.version < 7:
            return []
        size = self.size
        first = [(i // 3, size - 11 + i % 3) for i in range(18)]
        return first + [(col, row) for row, col in first]

    def draw_format(self, mask: int) -> None:
        """Writes both copies of the 15-bit format information (level, mask
        and its BCH check) and the always-dark module."""
        data = EC_FORMAT_BITS[self.ec_level] << 3 | mask
        remainder = data
        for _ in range(10):
            remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537)
        bits = (data << 10 | remainder) ^ 0x5412
        for i, (row, col) in enumerate(self._format_cells()):
            self._set_function(row, col, _bit(bits, i % 15))
        self._set_function(self.size - 8, 8, True)

    def draw_version(self) -> None:
        """Writes both copies of the 18-bit version information (version 7
        and up)."""
        if self.version < 7:
            return
        remainder = self.version
        for _ in range(12):
            remainder = (remainder << 1) ^ ((remainder >> 11) * 0x1F25)
        bits = self.version << 12 | remainder
        for i, (row, col) in enumerate(self._version_cells()):
            self._set_function(row, col, _bit(bits, i % 18))

    # -- codewords ------------------------------------------------------------

    def codewords(self, data: Sequence[int]) -> list[int]:
        """``data`` split into blocks, each with its check symbols, all
        interleaved into the codeword stream of the symbol."""
        num_blocks, ecc_len = ec_block_params(self.version, self.ec_level)
        total = raw_module_count(self.version) // 8
        num_short = num_blocks - total % num_blocks
        short_len = total // num_blocks
        blocks: list[tuple[list[int], list[int]]] = []
        position = 0
        for i in range(num_blocks):
            data_len = short_len - ecc_len + (0 if i < num_short else 1)
            chunk = list(data[position : position + data_len])
            position += data_len
            blocks.append((chunk, _rs_remainder(chunk, ecc_len)))
        stream: list[int] = []
        for i in range(short_len - ecc_len + 1):  # data, column by column
            for chunk, _ in blocks:
                if i < len(chunk):
                    stream.append(chunk[i])
        for i in range(ecc_len):  # then the check symbols
            for _, ecc in blocks:
                stream.append(ecc[i])
        return stream

    def draw_codewords(self, codewords: Sequence[int]) -> None:
        """Writes the codeword bits along the standard zigzag scan."""
        bit_index = 0
        total_bits = len(codewords) * 8
        for right in range(self.size - 1, 0, -2):  # right column of each pair
            if right <= 6:
                right -= 1  # the timing column is skipped
            upward = (right + 1) & 2 == 0
            for vert in range(self.size):
                row = self.size - 1 - vert if upward else vert
                for col in (right, right - 1):
                    if not self.is_function[row][col] and bit_index < total_bits:
                        bit = (codewords[bit_index >> 3] >> (7 - (bit_index & 7))) & 1
                        self.modules[row][col] = bool(bit)
                        bit_index += 1

    # -- masking --------------------------------------------------------------

    def apply_mask(self, mask: int) -> None:
        """Inverts the data modules the mask selects (its own inverse)."""
        for row in range(self.size):
            for col in range(self.size):
                if not self.is_function[row][col] and mask_flips(mask, row, col):
                    self.modules[row][col] = not self.modules[row][col]

    def apply_best_mask(self) -> int:
        """Applies the mask with the lowest penalty score and returns it
        (the first one on a tie)."""
        best_mask, best_penalty = 0, None
        for mask in range(8):
            self.apply_mask(mask)
            penalty = self.penalty()
            if best_penalty is None or penalty < best_penalty:
                best_mask, best_penalty = mask, penalty
            self.apply_mask(mask)  # the same XOR undoes the trial
        self.apply_mask(best_mask)
        return best_mask

    def penalty(self) -> int:
        """The standard's four penalty rules over the whole symbol: N1 for
        runs of equal modules, N2 for 2x2 blocks of one colour, N3 for
        finder-like patterns and N4 for the share of dark modules.

        Three points are the reading of the encoder the golden matrices
        are pinned from (segno): the format and version information are
        still light while scoring, N3 counts the exact seven-module
        pattern, and N4 rounds its steps down. Other well-known
        generators differ on some of them — ZXing, python-qrcode and
        Nayuki's QR-Code-generator draw the format information first;
        Nayuki's also reads N3 as a run ratio at any scale — and may
        then prefer another, equally valid, mask.
        """
        size = self.size
        rows = [bytes(map(int, row)) for row in self.modules]
        columns = [bytes(row[col] for row in rows) for col in range(size)]
        score = 0
        for line in rows + columns:  # N1 and N3
            score += _run_penalty(line) + _pattern_penalty(line)
        for row, below in itertools.pairwise(rows):  # N2
            for col in range(size - 1):
                if row[col] == row[col + 1] == below[col] == below[col + 1]:
                    score += 3
        dark = sum(map(sum, rows))
        total = size * size
        return score + 10 * (abs(20 * dark - 10 * total) // total)  # N4


def _bit(value: int, index: int) -> bool:
    return (value >> index) & 1 == 1


def _run_penalty(line: bytes) -> int:
    """N1: 3 points for five modules of one colour in a row, and one more
    for each further module of the run."""
    score = 0
    run = 1
    for previous, current in itertools.pairwise(line):
        if current != previous:
            run = 1
        else:
            run += 1
            if run >= 5:
                score += 3 if run == 5 else 1
    return score


def _pattern_penalty(line: bytes) -> int:
    """N3: 40 points per finder-like pattern — the seven modules 1011101
    with at least four light modules before or after it (the edge of the
    symbol counts as light). Occurrences are counted from left to right,
    without overlap."""
    score = 0
    start = 0
    while (index := line.find(_N3_PATTERN, start)) != -1:
        end = index + 7
        if not any(line[max(index - 4, 0) : index]) or not any(line[end : end + 4]):
            score += 40
            start = end
        else:
            start = index + 4
    return score


# ── public surface ──────────────────────────────────────────────────────────


def encode_matrix(text: str, ec_level: str = DEFAULT_EC_LEVEL) -> list[list[bool]]:
    """The QR symbol for ``text`` as a module matrix: rows top to bottom,
    ``True`` for a dark module. Byte mode, the smallest version that
    fits, the mask with the lowest penalty. ``ValueError`` if ``text``
    fits no symbol at ``ec_level``, or the level is unknown."""
    level = _check_level(ec_level)
    data = text.encode("utf-8")
    version = _select_version(len(data), level)
    symbol = _Symbol(version, level)
    symbol.draw_function_patterns()
    symbol.draw_codewords(symbol.codewords(_data_codewords(data, version, level)))
    mask = symbol.apply_best_mask()
    symbol.draw_format(mask)
    symbol.draw_version()
    return symbol.modules


def function_map(version: int) -> frozenset[tuple[int, int]]:
    """Every ``(row, col)`` a symbol of this version reserves for
    function patterns — all the rest carry codewords or remainder bits."""
    symbol = _Symbol(version, DEFAULT_EC_LEVEL)
    symbol.draw_function_patterns()
    return frozenset(
        (row, col)
        for row in range(symbol.size)
        for col in range(symbol.size)
        if symbol.is_function[row][col]
    )


def render_terminal(
    matrix: Sequence[Sequence[bool]],
    quiet_zone: int = DEFAULT_QUIET_ZONE,
    colors: bool = False,
) -> str:
    """The matrix as terminal text: two module rows per line of
    half-height block characters, framed by ``quiet_zone`` light modules
    on every side. With ``colors`` every line is forced black on white,
    so a dark terminal theme cannot invert the code."""
    size = len(matrix)
    width = len(matrix[0])
    lines = []
    for top in range(-quiet_zone, size + quiet_zone, 2):
        bottom = top + 1
        chars = []
        for col in range(-quiet_zone, width + quiet_zone):
            if _dark(matrix, top, col):
                chars.append(_FULL_BLOCK if _dark(matrix, bottom, col) else _UPPER_HALF)
            else:
                chars.append(_LOWER_HALF if _dark(matrix, bottom, col) else _LIGHT)
        line = "".join(chars)
        lines.append(f"{_COLOR_ON}{line}{_COLOR_OFF}" if colors else line)
    return "\n".join(lines)


def _dark(matrix: Sequence[Sequence[bool]], row: int, col: int) -> bool:
    if not 0 <= row < len(matrix) or not 0 <= col < len(matrix[row]):
        return False  # the quiet zone
    return bool(matrix[row][col])
