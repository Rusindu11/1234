"""Sinhala + Latin text rendering for the Hornet review video.

Pillow in this environment is built without libraqm, which means complex
shaping (Sinhala conjuncts, vowel signs that reorder around the base glyph)
is broken in ImageDraw.text(). This module shapes with HarfBuzz and rasterises
with FreeType, so Sinhala renders correctly, and falls back per-character to a
Latin face for numbers, units and brand names.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import freetype
import uharfbuzz as hb
from PIL import Image, ImageFilter

FONT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts"
)


class Font:
    _cache: dict[str, "Font"] = {}

    def __init__(self, path: str):
        self.path = path
        blob = hb.Blob.from_file_path(path)
        self.hb_face = hb.Face(blob)
        self.hb_font = hb.Font(self.hb_face)
        self.upem = self.hb_face.upem
        self.ft = freetype.Face(path)
        self._glyph_cache: dict[tuple[int, int], tuple[Image.Image, int, int]] = {}
        self._cover: dict[int, bool] = {}

    @classmethod
    def get(cls, name: str) -> "Font":
        if name not in cls._cache:
            cls._cache[name] = Font(os.path.join(FONT_DIR, name))
        return cls._cache[name]

    def covers(self, ch: str) -> bool:
        cp = ord(ch)
        if cp not in self._cover:
            self._cover[cp] = self.ft.get_char_index(cp) != 0
        return self._cover[cp]

    # ---- shaping ---------------------------------------------------------
    def shape(self, text: str, size: float) -> list[tuple[int, float, float, float]]:
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        self.hb_font.scale = (int(size * 64), int(size * 64))
        hb.shape(self.hb_font, buf)
        return [
            (i.codepoint, p.x_advance / 64.0, p.x_offset / 64.0, p.y_offset / 64.0)
            for i, p in zip(buf.glyph_infos, buf.glyph_positions)
        ]

    # ---- rasterising -----------------------------------------------------
    def glyph(self, gid: int, size: int) -> tuple[Image.Image, int, int]:
        key = (gid, size)
        hit = self._glyph_cache.get(key)
        if hit is not None:
            return hit
        self.ft.set_pixel_sizes(0, size)
        self.ft.load_glyph(gid, freetype.FT_LOAD_RENDER | freetype.FT_LOAD_TARGET_NORMAL)
        g = self.ft.glyph
        bm = g.bitmap
        if bm.width and bm.rows:
            mask = Image.frombytes("L", (bm.width, bm.rows), bytes(bm.buffer))
        else:
            mask = Image.new("L", (1, 1), 0)
        res = (mask, g.bitmap_left, g.bitmap_top)
        self._glyph_cache[key] = res
        return res

    def vertical_metrics(self, size: int) -> tuple[int, int]:
        self.ft.set_pixel_sizes(0, size)
        return self.ft.size.ascender >> 6, -self.ft.size.descender >> 6


def _runs(text: str, primary: Font, fallback: Font) -> list[tuple[Font, str]]:
    """Split text into runs that a single font can shape."""
    runs: list[tuple[Font, str]] = []
    for ch in text:
        f = primary if primary.covers(ch) else fallback
        if runs and runs[-1][0] is f:
            runs[-1] = (f, runs[-1][1] + ch)
        else:
            runs.append((f, ch))
    return runs


@dataclass
class TextStyle:
    fill: tuple[int, int, int, int] | None = (255, 255, 255, 255)
    stroke: tuple[int, int, int, int] | None = None
    stroke_width: int = 0
    letter_spacing: float = 0.0
    line_height: float = 1.0
    align: str = "left"
    shadow: tuple[int, int, int, int] | None = None
    shadow_offset: tuple[int, int] = (0, 6)
    shadow_blur: float = 6.0


# ---------------------------------------------------------------------------
# layout / measure
# ---------------------------------------------------------------------------
def _layout_lines(
    text: str,
    font: Font,
    size: float,
    latin: Font,
    letter_spacing: float,
    max_width: int | None,
    line_height: float,
) -> list[dict]:
    if max_width:
        words = text.split(" ")
        lines: list[str] = []
        cur = ""
        for w in words:
            cand = (cur + " " + w) if cur else w
            if cur and _line_width(cand, font, latin, size, letter_spacing) > max_width:
                lines.append(cur)
                cur = w
            else:
                cur = cand
        lines.append(cur)
    else:
        lines = text.split("\n")

    asc, desc = font.vertical_metrics(int(size))
    line_h = (asc + desc) * line_height
    out = []
    for line in lines:
        glyphs = []
        x = 0.0
        for f, chunk in _runs(line, font, latin):
            for gid, adv, xo, yo in f.shape(chunk, size):
                glyphs.append((f, gid, x + xo, yo, size))
                x += adv + letter_spacing
        out.append({"glyphs": glyphs, "width": x, "line_h": line_h})
    return out


def _line_width(text: str, font: Font, latin: Font, size: float, ls: float) -> float:
    w = 0.0
    for f, chunk in _runs(text, font, latin):
        w += sum(a + ls for _, a, _, _ in f.shape(chunk, size))
    return w


def measure(
    text: str,
    font: Font,
    size: float,
    latin: Font | None = None,
    letter_spacing: float = 0.0,
    max_width: int | None = None,
    line_height: float = 1.0,
) -> tuple[int, int]:
    lines = _layout_lines(text, font, size, latin or font, letter_spacing, max_width, line_height)
    return (
        int(round(max(l["width"] for l in lines))),
        int(round(sum(l["line_h"] for l in lines))),
    )


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------
def _tint(mask: Image.Image, color, alpha: int = 255) -> Image.Image:
    layer = Image.new("RGBA", mask.size, tuple(color[:3]) + (0,))
    a = mask
    if alpha < 255:
        a = a.point(lambda v: v * alpha // 255)
    layer.putalpha(a)
    return layer


def _dilate(mask: Image.Image, width: int) -> Image.Image:
    out = mask
    for _ in range(width):
        out = out.filter(ImageFilter.MaxFilter(3))
    return out.point(lambda v: v)  # keep as L


def render(
    text: str,
    font: Font,
    size: float,
    style: TextStyle | None = None,
    latin: Font | None = None,
    max_width: int | None = None,
    padding: int | None = None,
) -> Image.Image:
    style = style or TextStyle()
    latin = latin or font
    lines = _layout_lines(text, font, size, latin, style.letter_spacing, max_width, style.line_height)
    asc, desc = font.vertical_metrics(int(size))
    sw = style.stroke_width if style.stroke else 0
    shadow_pad = 0
    if style.shadow:
        shadow_pad = int(style.shadow_blur * 2 + max(abs(style.shadow_offset[0]), abs(style.shadow_offset[1])))
    pad = padding if padding is not None else int(size * 0.30)
    total_w = max(l["width"] for l in lines)
    total_h = sum(l["line_h"] for l in lines)
    W = int(total_w + 2 * pad + 2 * sw + 2 * shadow_pad) + 2
    H = int(total_h + 2 * pad + 2 * sw + 2 * shadow_pad) + 2


    masks: list[tuple[Image.Image, int, int]] = []
    y = pad + sw + shadow_pad
    for line in lines:
        x0 = pad + sw + shadow_pad
        if style.align == "center":
            x0 += (W - 2 * (pad + sw + shadow_pad) - line["width"]) / 2
        elif style.align == "right":
            x0 += W - 2 * (pad + sw + shadow_pad) - line["width"]
        base = y + asc
        for f, gid, gx, gy, gsize in line["glyphs"]:
            mask, left, top = f.glyph(gid, int(round(gsize)))
            masks.append((mask, int(round(x0 + gx + left)), int(round(base - gy - top)), ))
        y += line["line_h"]

    img = Image.new("RGBA", (max(W, 1), max(H, 1)), (0, 0, 0, 0))

    if style.shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        for mask, px, py in masks:
            sh.alpha_composite(_tint(mask, style.shadow), (px + style.shadow_offset[0], py + style.shadow_offset[1]))
        sh = sh.filter(ImageFilter.GaussianBlur(style.shadow_blur))
        img.alpha_composite(sh)

    if sw:
        st = Image.new("RGBA", img.size, (0, 0, 0, 0))
        for mask, px, py in masks:
            st.alpha_composite(_tint(_dilate(mask, sw), style.stroke), (px - sw, py - sw))
        img.alpha_composite(st)

    if style.fill:
        fg = Image.new("RGBA", img.size, (0, 0, 0, 0))
        for mask, px, py in masks:
            fg.alpha_composite(_tint(mask, style.fill), (px, py))
        img.alpha_composite(fg)
    return img


def compose(
    canvas: Image.Image,
    text: str,
    font: Font,
    size: float,
    xy: tuple[float, float],
    style: TextStyle | None = None,
    latin: Font | None = None,
    max_width: int | None = None,
    alpha: float = 1.0,
) -> tuple[int, int]:
    """Render and alpha-composite text on `canvas`; returns (w, h)."""
    img = render(text, font, size, style, latin, max_width)
    if alpha < 1.0:
        img.putalpha(img.getchannel("A").point(lambda v: int(v * alpha)))
    canvas.alpha_composite(img, (int(xy[0]), int(xy[1])))
    return img.width, img.height
