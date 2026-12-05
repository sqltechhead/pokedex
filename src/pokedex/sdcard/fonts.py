"""Bitmap fonts (PCF) for the Pico, drawn from DejaVu Sans with Pillow.

CircuitPython can't render TrueType, so each size the screens use becomes
its own font file holding only the characters that actually appear: every
name and entry on the card, plus the firmware's own labels and button hints.

PCF rather than BDF because of loading speed: adafruit_bitmap_font decodes a
BDF's hex rows pixel by pixel in Python (about 25 ms a glyph on the Pico, so
the fonts took minutes), while a PCF's glyphs are copied straight into
bitmaps by bitmaptools.readinto. The layout written here is the subset that
adafruit_bitmap_font's PCF reader expects (bitmap format 0xE, big-endian).
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS_DIR = Path(__file__).parent / "fonts"
REGULAR = FONTS_DIR / "DejaVuSans.ttf"
BOLD = FONTS_DIR / "DejaVuSans-Bold.ttf"


@dataclass(frozen=True)
class FontSpec:
    filename: str
    ttf: Path
    size: int


# Must match FONT_FILES in firmware/lib/dex/screens.py.
FONTS = (
    FontSpec("title.pcf", BOLD, 18),
    FontSpec("name.pcf", BOLD, 16),
    FontSpec("body.pcf", REGULAR, 13),
    FontSpec("bold.pcf", BOLD, 12),
    FontSpec("small.pcf", REGULAR, 11),
)
ASCII = "".join(chr(c) for c in range(32, 127))

# PCF table types and format flags (https://fontforge.org/docs/techref/pcf-format.html).
PCF_ACCELERATORS = 1 << 1
PCF_METRICS = 1 << 2
PCF_BITMAPS = 1 << 3
PCF_BDF_ENCODINGS = 1 << 5
MSB_FIRST = 0x0C
"""Most significant byte and bit first; the reader only supports big-endian."""
BITMAP_FORMAT = MSB_FIRST | 2
"""0xE: rows padded to 4 bytes, the only bitmap format the reader accepts."""
ACCEL_WITH_INK_BOUNDS = 0x100
NO_GLYPH = 0xFFFF


def charset(*texts: str) -> str:
    """Printable ASCII plus every other character in texts, sorted."""
    chars = set(ASCII)
    for text in texts:
        chars.update(c for c in text if c.isprintable())
    return "".join(sorted(chars))


def write_pcf(spec: FontSpec, chars: str, dest: Path) -> None:
    font = ImageFont.truetype(str(spec.ttf), spec.size)
    glyphs = [_glyph(font, c) for c in chars]
    # The glyphs' real extent, not Pillow's getmetrics(), which adds line spacing:
    # adafruit_display_text's bitmap_label positions text by the font's ascent, so
    # extra space there draws every label several pixels too low.
    ascent = max(g.height + g.y_offset for g in glyphs)
    descent = max(-g.y_offset for g in glyphs)
    tables = {
        PCF_ACCELERATORS: _accelerators(glyphs, ascent, descent),
        PCF_METRICS: _metrics(glyphs),
        PCF_BITMAPS: _bitmaps(glyphs),
        PCF_BDF_ENCODINGS: _encodings(glyphs),
    }
    offset = 8 + 16 * len(tables)
    toc, body = [], b""
    for kind, (fmt, data) in sorted(tables.items()):
        toc.append(struct.pack("<4I", kind, fmt, len(data), offset))
        data += bytes(-len(data) % 4)  # each table starts on a 4-byte boundary
        body += data
        offset += len(data)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"\x01fcp" + struct.pack("<I", len(tables)) + b"".join(toc) + body)


def _metric(g: "Glyph") -> tuple[int, ...]:
    """left/right side bearing, advance, ascent, descent, attributes."""
    return (g.x_offset, g.x_offset + g.width, g.advance, g.height + g.y_offset, -g.y_offset, 0)


def _accelerators(glyphs: list["Glyph"], ascent: int, descent: int) -> tuple[int, bytes]:
    metrics = [_metric(g) for g in glyphs]
    low = struct.pack(">5hH", *(min(m[i] for m in metrics) for i in range(6)))
    high = struct.pack(">5hH", *(max(m[i] for m in metrics) for i in range(6)))
    fmt = MSB_FIRST | ACCEL_WITH_INK_BOUNDS
    flags = struct.pack(">8B3I", 0, 0, 0, 0, 0, 0, 0, 0, ascent, descent, 0)
    return fmt, struct.pack("<I", fmt) + flags + low + high + low + high


def _metrics(glyphs: list["Glyph"]) -> tuple[int, bytes]:
    rows = b"".join(struct.pack(">5hH", *_metric(g)) for g in glyphs)
    return MSB_FIRST, struct.pack("<I", MSB_FIRST) + struct.pack(">I", len(glyphs)) + rows


def _bitmaps(glyphs: list["Glyph"]) -> tuple[int, bytes]:
    offsets, data = [], b""
    for g in glyphs:
        offsets.append(len(data))
        for row in g.rows:
            packed = bytes.fromhex(row)
            data += packed + bytes(-len(packed) % 4)
    # Total size for each row padding (1, 2, 4, 8 bytes); only the 4-byte one is stored.
    sizes = [
        sum(g.height * -(-((g.width + 7) // 8) // pad) * pad for g in glyphs)
        for pad in (1, 2, 4, 8)
    ]
    head = struct.pack("<I", BITMAP_FORMAT) + struct.pack(">I", len(glyphs))
    return BITMAP_FORMAT, head + struct.pack(f">{len(glyphs)}I", *offsets) + struct.pack(
        ">4I", *sizes
    ) + data


def _encodings(glyphs: list["Glyph"]) -> tuple[int, bytes]:
    """A grid of glyph indices by high byte (rows) and low byte (columns) of the code point."""
    highs = [g.code >> 8 for g in glyphs]
    lows = [g.code & 0xFF for g in glyphs]
    min_hi, max_hi, min_lo, max_lo = min(highs), max(highs), min(lows), max(lows)
    columns = max_lo - min_lo + 1
    grid = [NO_GLYPH] * ((max_hi - min_hi + 1) * columns)
    for index, g in enumerate(glyphs):
        grid[((g.code >> 8) - min_hi) * columns + (g.code & 0xFF) - min_lo] = index
    head = struct.pack("<I", MSB_FIRST) + struct.pack(
        ">5h", min_lo, max_lo, min_hi, max_hi, ord("?")
    )
    return MSB_FIRST, head + struct.pack(f">{len(grid)}H", *grid)


@dataclass(frozen=True)
class Glyph:
    code: int
    advance: int
    width: int
    height: int
    x_offset: int
    y_offset: int
    """Bottom row's distance above the baseline (negative for descenders)."""
    rows: tuple[str, ...]
    """Each row as hex, padded to whole bytes, most significant bit leftmost."""


def _glyph(font: ImageFont.FreeTypeFont, char: str) -> Glyph:
    advance = round(font.getlength(char))
    left, top, right, bottom = font.getbbox(char, anchor="ls")
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:  # a space: one blank pixel, as displayio has no 0x0 bitmap
        return Glyph(ord(char), advance, 1, 1, 0, 0, ("00",))
    image = Image.new("L", (width, height), 0)
    ImageDraw.Draw(image).text((-left, -top), char, font=font, fill=255, anchor="ls")
    pixels = image.load()
    rows = []
    for y in range(height):
        bits = 0
        for x in range(width):
            bits = bits << 1 | (pixels[x, y] >= 128)
        padded = (width + 7) // 8 * 8
        rows.append(f"{bits << (padded - width):0{padded // 4}X}")
    return Glyph(ord(char), advance, width, height, left, -bottom, tuple(rows))
