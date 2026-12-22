"""Tiny pixel-art toolkit for the share graphic: palette, two fonts, shapes, PNG output.

Provenance: both bitmap fonts and every shape were drawn for this project. Nothing is
traced, converted from a font file or loaded from disk, so there are no asset licenses.
"""

from __future__ import annotations

import math
import struct
import zlib
from collections.abc import Iterable
from typing import Callable

SIZE = 300   # logical pixels per side
SCALE = 4    # each logical pixel becomes a 4x4 block: 1200x1200

PALETTE = [
    (0xF9, 0xF1, 0xE1), (0x15, 0x12, 0x19), (0xEF, 0x3E, 0x27), (0xFD, 0xC4, 0x2D),
    (0xF7, 0x98, 0x26), (0x76, 0xED, 0xA8), (0x3F, 0xC4, 0x82), (0xFF, 0xFD, 0xF6),
    (0xE9, 0xDC, 0xC2),
]
CREAM, INK, RED, YELLOW, ORANGE, MINT, GREEN, WHITE, SAND = range(len(PALETTE))

# Font sheets: a line of characters, then the rows of those glyphs side by side.
_HEAVY = """
A B C D E F G H I
.####. #####. .####. #####. ###### ###### .####. ##..## ##
##..## ##..## ##..## ##..## ##.... ##.... ##..## ##..## ##
##..## ##..## ##.... ##..## ##.... ##.... ##.... ##..## ##
##..## #####. ##.... ##..## #####. #####. ##.### ###### ##
###### ##..## ##.... ##..## ##.... ##.... ##..## ##..## ##
##..## ##..## ##.... ##..## ##.... ##.... ##..## ##..## ##
##..## ##..## ##..## ##..## ##.... ##.... ##..## ##..## ##
##..## #####. .####. #####. ###### ##.... .####. ##..## ##

J K L M N O P Q R
....## ##..## ##.... ##...## ##..## .####. #####. .####. #####.
....## ##..## ##.... ###.### ###.## ##..## ##..## ##..## ##..##
....## ##.##. ##.... ####### ###### ##..## ##..## ##..## ##..##
....## ####.. ##.... ##.#.## ###### ##..## ##..## ##..## ##..##
....## ####.. ##.... ##...## ##.### ##..## #####. ##..## #####.
##..## ##.##. ##.... ##...## ##..## ##..## ##.... ##..## ##.##.
##..## ##..## ##.... ##...## ##..## ##..## ##.... ##.##. ##..##
.####. ##..## ###### ##...## ##..## .####. ##.... .##.## ##..##

S T U V W X Y Z
.####. ###### ##..## ##..## ##...## ##..## ##..## ######
##..## ..##.. ##..## ##..## ##...## ##..## ##..## ....##
##.... ..##.. ##..## ##..## ##...## .####. ##..## ...##.
.####. ..##.. ##..## ##..## ##...## ..##.. .####. ..##..
....## ..##.. ##..## ##..## ##.#.## ..##.. ..##.. ..##..
....## ..##.. ##..## ##..## ####### .####. ..##.. .##...
##..## ..##.. ##..## .####. ###.### ##..## ..##.. ##....
.####. ..##.. .####. ..##.. ##...## ##..## ..##.. ######

0 1 2 3 4 5 6 7 8 9
.####. ..##. .####. .####. ...##. ###### .####. ###### .####. .####.
##..## .###. ##..## ##..## ..###. ##.... ##..## ....## ##..## ##..##
##..## ####. ....## ....## .####. ##.... ##.... ....## ##..## ##..##
##..## ..##. ...##. ..###. ##.##. #####. #####. ...##. .####. ##..##
##..## ..##. ..##.. ....## ##.##. ....## ##..## ..##.. ##..## .#####
##..## ..##. .##... ....## ###### ....## ##..## ..##.. ##..## ....##
##..## ..##. ##.... ##..## ...##. ##..## ##..## ..##.. ##..## ##..##
.####. ##### ###### .####. ...##. .####. .####. ..##.. .####. .####.

. , + / ? < '
.. .. ...... ....## .####. ....## ##
.. .. ...... ....## ##..## ...##. ##
.. .. ..##.. ...##. ....## ..##.. .#
.. .. ..##.. ...##. ...##. .##... ..
.. .. ###### ..##.. ..##.. .##... ..
.. ## ..##.. ..##.. ...... ..##.. ..
## ## ..##.. .##... ..##.. ...##. ..
## .# ...... .##... ..##.. ....## ..
"""

_LIGHT = """
A B C D E F G H I J K L M
.###. ####. .###. ####. ##### ##### .###. #...# ### ..### #...# #.... #...#
#...# #...# #...# #...# #.... #.... #...# #...# .#. ...#. #..#. #.... ##.##
#...# #...# #.... #...# #.... #.... #.... #...# .#. ...#. #.#.. #.... #.#.#
##### ####. #.... #...# ####. ####. #.### ##### .#. ...#. ##... #.... #.#.#
#...# #...# #.... #...# #.... #.... #...# #...# .#. ...#. #.#.. #.... #...#
#...# #...# #...# #...# #.... #.... #...# #...# .#. #..#. #..#. #.... #...#
#...# ####. .###. ####. ##### #.... .###. #...# ### .##.. #...# ##### #...#

N O P Q R S T U V W X Y Z
#...# .###. ####. .###. ####. .#### ##### #...# #...# #...# #...# #...# #####
##..# #...# #...# #...# #...# #.... ..#.. #...# #...# #...# #...# #...# ....#
##..# #...# #...# #...# #...# #.... ..#.. #...# #...# #...# .#.#. .#.#. ...#.
#.#.# #...# ####. #...# ####. .###. ..#.. #...# #...# #.#.# ..#.. ..#.. ..#..
#..## #...# #.... #.#.# #.#.. ....# ..#.. #...# #...# #.#.# .#.#. ..#.. .#...
#..## #...# #.... #..#. #..#. ....# ..#.. #...# .#.#. ##.## #...# ..#.. #....
#...# .###. #.... .##.# #...# ####. ..#.. .###. ..#.. #...# #...# ..#.. #####

0 1 2 3 4 5 6 7 8 9
.###. .#. .###. .###. ...#. ##### .###. ##### .###. .###.
#...# ##. #...# #...# ..##. #.... #...# ....# #...# #...#
#..## .#. ....# ....# .#.#. ####. #.... ...#. #...# #...#
#.#.# .#. ...#. ..##. #..#. ....# ####. ..#.. .###. .####
##..# .#. ..#.. ....# ##### ....# #...# ..#.. #...# ....#
#...# .#. .#... #...# ...#. #...# #...# ..#.. #...# #...#
.###. ### ##### .###. ...#. .###. .###. ..#.. .###. .###.

. , : + / -
. .. . ..... ....# ....
. .. . ..... ....# ....
. .. # ..#.. ...#. ....
. .. . ..#.. ..#.. ####
. .. . ##### .#... ....
. .# # ..#.. #.... ....
# #. . ..#.. #.... ....

a b c e f g h i l
..... #.... .... ..... ..## ..... #.... # #
..... #.... .... ..... .#.. ..... #.... . #
.###. ####. .### .###. #### .#### ####. # #
....# #...# #... #...# .#.. #...# #...# # #
.#### #...# #... ##### .#.. #...# #...# # #
#...# #...# #... #.... .#.. #...# #...# # #
.#### ####. .### .#### .#.. .#### #...# # #
..... ..... .... ..... .... ....# ..... . .
..... ..... .... ..... .... .###. ..... . .

m n o p r s t u w y
..... ..... ..... ..... .... .... .#.. ..... ..... .....
..... ..... ..... ..... .... .... .#.. ..... ..... .....
##.#. ####. .###. ####. #.## .### #### #...# #...# #...#
#.#.# #...# #...# #...# ##.. #... .#.. #...# #...# #...#
#.#.# #...# #...# #...# #... .##. .#.. #...# #.#.# #...#
#.#.# #...# #...# #...# #... ...# .#.. #...# #.#.# #...#
#.#.# #...# .###. ####. #... ###. ..## .#### .#.#. .####
..... ..... ..... #.... .... .... .... ..... ..... ....#
..... ..... ..... #.... .... .... .... ..... ..... .###.
"""

def _font(sheet: str) -> dict:
    glyphs = {}
    for block in sheet.strip().split("\n\n"):
        head, *rows = block.split("\n")
        columns = [row.split(" ") for row in rows]
        for i, ch in enumerate(head.split(" ")):
            glyphs[ch] = [row[i] for row in columns]
    return glyphs


HEAVY, LIGHT = _font(_HEAVY), _font(_LIGHT)
SPACE = {id(HEAVY): 4, id(LIGHT): 4}


def text_width(text: str, font: dict, scale: int = 1) -> int:
    widths = [SPACE[id(font)] if c == " " else len(font[c][0]) + 1 for c in text]
    return (sum(widths) - 1) * scale if widths else 0


def _enlarge(points: set, scale: int) -> set:
    """Scale a bitmap up, taking one step off each outer corner so big type looks cut, not blocky."""
    out = set()
    cut = scale // 3
    for x, y in points:
        n, s = (x, y - 1) in points, (x, y + 1) in points
        w, e = (x - 1, y) in points, (x + 1, y) in points
        for j in range(scale):
            for i in range(scale):
                left, top = i, j
                right, bottom = scale - 1 - i, scale - 1 - j
                if ((not n and not w and left + top < cut) or (not n and not e and right + top < cut)
                        or (not s and not w and left + bottom < cut)
                        or (not s and not e and right + bottom < cut)):
                    continue
                out.add((x * scale + i, y * scale + j))
    return out


class Canvas:
    def __init__(self, background: int = CREAM):
        self.rows = [bytearray([background]) * SIZE for _ in range(SIZE)]

    def put(self, points: Iterable, color: int, dx: int = 0, dy: int = 0) -> None:
        for x, y in points:
            x, y = x + dx, y + dy
            if 0 <= x < SIZE and 0 <= y < SIZE:
                self.rows[y][x] = color

    def rect(self, x: int, y: int, w: int, h: int, color: int, cut: int = 0) -> None:
        """Filled box; cut steps the corners in by that many pixels."""
        for j in range(h):
            edge = min(j, h - 1 - j)
            inset = max(0, cut - edge)
            for i in range(inset, w - inset):
                self.rows[y + j][x + i] = color

    def text(self, x: int, y: int, text: str, font: dict, color: int, scale: int = 1) -> int:
        """Draw text and return the x just past it. Unknown characters are an error."""
        points, cursor = set(), 0
        for ch in text:
            if ch == " ":
                cursor += SPACE[id(font)]
                continue
            glyph = font[ch]
            points |= {(cursor + i, j) for j, row in enumerate(glyph) for i, c in enumerate(row) if c == "#"}
            cursor += len(glyph[0]) + 1
        self.put(_enlarge(points, scale) if scale > 1 else points, color, x, y)
        return x + cursor * scale

    def shape(self, points: set, color: int, outline: int = 2, shadow: int = 0) -> None:
        if outline:
            r = outline
            brush = [(i, j) for i in range(-r, r + 1) for j in range(-r, r + 1) if i * i + j * j <= r * r + 1]
            edge = {(x + i, y + j) for x, y in points for i, j in brush}
            for step in range(shadow, 0, -1):
                self.put(edge, INK, step, step)
            self.put(edge, INK)
        self.put(points, color)

    def png(self) -> bytes:
        raw = bytearray()
        for row in self.rows:
            line = b"\0" + b"".join(bytes([c]) * SCALE for c in row)
            raw += line * SCALE

        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        side = SIZE * SCALE
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 3, 0, 0, 0))
                + chunk(b"PLTE", b"".join(bytes(c) for c in PALETTE))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


# ---- shapes -------------------------------------------------------------------

def region(x0: int, y0: int, x1: int, y1: int, inside: Callable[[float, float], bool]) -> set:
    return {(x, y) for x in range(x0, x1) for y in range(y0, y1) if inside(x + 0.5, y + 0.5)}


def disc(cx: float, cy: float, rx: float, ry: float) -> set:
    return region(int(cx - rx) - 1, int(cy - ry) - 1, int(cx + rx) + 2, int(cy + ry) + 2,
                  lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1)


def line(x0: float, y0: float, x1: float, y1: float) -> set:
    n = max(1, int(max(abs(x1 - x0), abs(y1 - y0))))
    return {(round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n)) for i in range(n + 1)}


def thick(points: set) -> set:
    return {(x + i, y + j) for x, y in points for i in (0, 1) for j in (0, 1)}


def sparkle(c: Canvas, cx: int, cy: int, r: int, color: int) -> None:
    star = region(cx - r - 1, cy - r - 1, cx + r + 2, cy + r + 2,
                  lambda x, y: math.sqrt(abs(x - cx - .5)) + math.sqrt(abs(y - cy - .5)) <= math.sqrt(r + .5))
    c.shape(star, color, outline=1)


def broom(c: Canvas, x: float, y: float, angle: float) -> None:
    """Broom with the top of its handle at x, y; angle is the lean from vertical in degrees."""
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def part(inside: Callable[[float, float], bool]) -> set:
        # u runs down the broom, v runs across it
        return region(int(x) - 40, 0, SIZE, int(y) + 125, lambda px, py: inside(
            (px - x) * sa + (py - y) * ca, (px - x) * ca - (py - y) * sa))

    def half(u: float) -> float:
        return 9 + 15 * ((u - 74) / 34) ** 0.8 if u > 74 else 9

    handle = part(lambda u, v: 0 <= u <= 66 and abs(v) <= 3)
    collar = part(lambda u, v: 64 <= u <= 74 and abs(v) <= 9)
    bristles = part(lambda u, v: 74 <= u <= 106 - 3 * (int(v + 40) // 4 % 2) and abs(v) <= half(u))
    for piece, color in ((bristles, YELLOW), (collar, RED), (handle, MINT)):
        c.shape(piece, color, outline=2, shadow=3)
    for piece, color in ((bristles, YELLOW), (collar, RED), (handle, MINT)):
        c.put(piece, color)
    c.put(part(lambda u, v: 0 <= u <= 62 and 1 <= v <= 3), GREEN)
    c.put(part(lambda u, v: 5 <= u <= 11 and abs(v) <= 3), WHITE)
    c.put(part(lambda u, v: 68 <= u <= 70 and abs(v) <= 9), YELLOW)
    c.put({p for p in part(lambda u, v: 88 <= u <= 101 and abs(v) <= half(u)) if sum(p) % 2 == 0}, ORANGE)
    for k in (-.66, -.33, 0, .33, .66):
        c.put(part(lambda u, v, k=k: 79 <= u <= 99 and abs(v - k * half(u)) <= .6), INK)


def ladybug(c: Canvas, cx: int, cy: int) -> None:
    for dx, dy in ((-13, -3), (-13, 4), (-11, 10), (13, -3), (13, 4), (11, 10)):
        c.put(thick(line(cx, cy + dy // 2, cx + dx, cy + dy)), INK)
    for side in (-1, 1):
        c.put(thick(line(cx + side * 3, cy - 8, cx + side * 7, cy - 15)), INK)
        c.put(disc(cx + side * 7 + .5, cy - 15, 2, 2), INK)
    c.shape(disc(cx + .5, cy + 1, 9.5, 9.5), RED)
    c.put(disc(cx + .5, cy - 6, 8, 5), INK)
    c.put({(cx, cy + j) for j in range(-2, 11)}, INK)
    for dx, dy in ((-5, 2), (5, 2), (-4, 7), (4, 7)):
        c.put(disc(cx + dx + .5, cy + dy, 1.6, 1.6), INK)
    for side in (-1, 1):
        c.put(disc(cx + side * 4 + .5, cy - 6, 2.7, 2.7), WHITE)
        c.put({(cx + side * 4 + i, cy - 6 + j) for i in (0, 1) for j in (-1, 0)}, INK)
