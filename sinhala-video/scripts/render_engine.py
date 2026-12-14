"""Frame compositor: graded photo plates, Sinhala kinetic type, data motion.

Renders 1920x1080x30 frames on demand; frames are piped to ffmpeg by
`assembly.py`. Everything expensive (photo grading, type rasterising,
gradients, vignette) is precomputed once per scene and reused.
"""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from textengine import Font, TextStyle, render
from timeline import FPS, H, SCENES, VO, W, Scene, build_timeline

ASSETS = Path(__file__).resolve().parent.parent / "assets"
IMG = ASSETS / "img"

YELLOW = (255, 208, 8)
YELLOW_D = (214, 158, 0)
INK = (10, 10, 12)
WHITE = (255, 255, 255)
GREEN = (74, 222, 128)
RED = (248, 90, 80)
CYAN = (110, 230, 255)
ORANGE = (255, 128, 32)


# ---------------------------------------------------------------------------
# easing / maths
# ---------------------------------------------------------------------------
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out(x: float) -> float:
    return 1 - (1 - clamp(x)) ** 3


def ease_in_out(x: float) -> float:
    x = clamp(x)
    return x * x * (3 - 2 * x)


def ease_out_back(x: float) -> float:
    x = clamp(x)
    c = 1.70158
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


# ---------------------------------------------------------------------------
# static infrastructure
# ---------------------------------------------------------------------------
def graded_image(name: str, width: int, height: int, lift: float = 1.0,
                 cool: float = 0.0, desat: float = 0.0) -> Image.Image:
    """Load, cover-crop to 16:9 at oversize, colour grade, return RGB."""
    im = Image.open(IMG / name).convert("RGB")
    # pre-scale so Ken Burns has room (1.22x)
    tw, th = int(width * 1.22), int(height * 1.22)
    sw, sh = im.size
    scale = max(tw / sw, th / sh)
    im = im.resize((int(sw * scale + 1), int(sh * scale + 1)), Image.LANCZOS)
    left = (im.width - tw) // 2
    top = (im.height - th) // 2
    im = im.crop((left, top, left + tw, top + th))

    a = np.asarray(im).astype(np.float32) / 255.0
    # filmic contrast curve
    a = np.clip((a - 0.045) * 1.12, 0, 1) ** 0.96
    # lift shadows toward cool teal, keep highlights warm
    if cool:
        h, w, _ = a.shape
        yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        a[..., 2] += cool * 0.06 * (1 - yy)
        a[..., 0] -= cool * 0.02 * (1 - yy)
    if desat:
        lum = a @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
        a = a * (1 - desat) + lum[..., None] * desat
    a *= lift
    im = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))
    return im


def radial_mask(size: tuple[int, int], inner: float = 0.42, outer: float = 1.16,
                strength: float = 0.82) -> Image.Image:
    w, h = size
    ys = np.linspace(-1, 1, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
    r = np.sqrt(xs**2 * 1.0 + ys**2 * 0.86)
    m = np.clip((r - inner) / (outer - inner), 0, 1) ** 1.5 * strength
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = (m * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def vertical_scrim(size: tuple[int, int], start: float = 0.34, strength: float = 0.96,
                   top_strength: float = 0.55) -> Image.Image:
    w, h = size
    yy = np.linspace(0, 1, h, dtype=np.float32)
    bottom = np.clip((yy - start) / (1 - start), 0, 1) ** 1.5 * strength
    top = np.clip((1 - yy / 0.34), 0, 1) ** 1.7 * top_strength
    a = np.clip(np.maximum(bottom, top), 0, 1)[:, None]
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def left_scrim(size: tuple[int, int], x_end: int = 1250, y_start: int = 300,
               strength: float = 0.88) -> Image.Image:
    """Dark gradient anchored to the left/bottom so overlaid copy stays legible."""
    w, h = size
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    gx = np.clip(1 - xs / (x_end / w), 0, 1) ** 1.25
    gy = np.clip((ys - y_start / h) / (1 - y_start / h), 0, 1) ** 0.85
    m = np.clip(gx * (0.28 + 0.72 * gy), 0, 1) * strength
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = (m * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def bullet_scrim(size: tuple[int, int], y_top: int, height: int = 260) -> Image.Image:
    w, h = size
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :]
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    gx = np.clip(1 - xs / 0.72, 0, 1) ** 0.9
    gy = np.clip((ys - y_top / h) / (1 - y_top / h), 0, 1) ** 0.7
    m = np.clip(gx * gy, 0, 1) * 0.92
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[..., 3] = (m * 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def rounded(draw: ImageDraw.ImageDraw, box, r, fill=None, outline=None, width=1):
    draw.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)


def chip(text: str, color=YELLOW) -> Image.Image:
    """Chapter chip: small yellow bar + Sinhala label on dark pill."""
    f = Font.get("Sinhala-Bold.ttf")
    lat = Font.get("Inter-SemiBold.ttf")
    pad_x, pad_y = 30, 16
    txt = render(text, f, 34, TextStyle(fill=WHITE), latin=lat)
    w, h = txt.width + pad_x * 2 + 18, txt.height + pad_y * 2 - 8
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rounded(d, (0, 0, w - 1, h - 1), 14, fill=(12, 12, 14, 205))
    d.rounded_rectangle((0, 0, 7, h - 1), radius=4, fill=color + (255,))
    img.alpha_composite(txt, (pad_x + 18, pad_y // 2))
    return img


def emoji_fire(size: int) -> Image.Image:
    """Vector flame because no colour-emoji font is available."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size
    d.polygon(
        [(s * 0.5, s * 0.02), (s * 0.72, s * 0.34), (s * 0.66, s * 0.52),
         (s * 0.86, s * 0.46), (s * 0.94, s * 0.72), (s * 0.78, s * 0.95),
         (s * 0.5, s * 1.0), (s * 0.22, s * 0.94), (s * 0.07, s * 0.72),
         (s * 0.18, s * 0.44), (s * 0.34, s * 0.54), (s * 0.30, s * 0.30)],
        fill=(255, 122, 26, 255),
    )
    d.polygon(
        [(s * 0.5, s * 0.28), (s * 0.66, s * 0.55), (s * 0.62, s * 0.74),
         (s * 0.5, s * 0.92), (s * 0.38, s * 0.74), (s * 0.36, s * 0.55)],
        fill=(255, 210, 40, 255),
    )
    return img


def bell_icon(size: int, color=(255, 255, 255, 255)) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size
    d.pieslice((s * 0.18, s * 0.14, s * 0.82, s * 0.86), 180, 360, fill=color)
    d.rectangle((s * 0.18, s * 0.48, s * 0.82, s * 0.72), fill=color)
    d.ellipse((s * 0.42, s * 0.72, s * 0.58, s * 0.90), fill=color)
    d.rectangle((s * 0.42, s * 0.02, s * 0.58, s * 0.20), fill=color)
    return img


def check_icon(size: int, ok: bool = True) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    col = GREEN if ok else RED
    d.ellipse((0, 0, size - 1, size - 1), fill=col + (46,))
    d.ellipse((0, 0, size - 1, size - 1), outline=col + (235,), width=max(2, size // 22))
    wd = max(3, size // 9)
    if ok:
        d.line([(size * 0.28, size * 0.52), (size * 0.44, size * 0.68), (size * 0.73, size * 0.34)],
               fill=col + (255,), width=wd, joint="curve")
    else:
        d.line([(size * 0.32, size * 0.32), (size * 0.68, size * 0.68)], fill=col + (255,), width=wd)
        d.line([(size * 0.68, size * 0.32), (size * 0.32, size * 0.68)], fill=col + (255,), width=wd)
    return img


# ---------------------------------------------------------------------------
# animated layers
# ---------------------------------------------------------------------------
@dataclass
class Layer:
    """A pre-rendered RGBA element with a timed entrance."""

    img: Image.Image
    pos: tuple[int, int]
    t_in: float = 0.0
    dur: float = 0.45
    slide: tuple[int, int] = (0, 26)
    scale_in: float = 1.0
    t_out: float | None = None
    out_dur: float = 0.32
    _masks: dict[int, Image.Image] | None = None

    def _mask(self, k: float) -> Image.Image:
        if self._masks is None:
            self._masks = {}
            base = self.img.getchannel("A")
            for i in range(1, 11):
                self._masks[i] = base.point(lambda v, i=i: v * i // 10)
        idx = int(round(clamp(k) * 10))
        if idx >= 10:
            return self.img.getchannel("A")
        return self._masks[max(1, idx)]

    def draw(self, canvas: Image.Image, t: float) -> None:
        if t < self.t_in:
            return
        k = ease_out((t - self.t_in) / self.dur) if self.dur > 0 else 1.0
        dx = int(self.slide[0] * (1 - k))
        dy = int(self.slide[1] * (1 - k))
        alpha = k
        if self.t_out is not None and t > self.t_out:
            alpha *= 1 - clamp((t - self.t_out) / self.out_dur)
        if alpha <= 0.02:
            return
        img = self.img
        pos = (self.pos[0] + dx, self.pos[1] + dy)
        if alpha < 0.995:
            canvas.paste(img, pos, self._mask(alpha))
        else:
            canvas.alpha_composite(img, pos)


# ---------------------------------------------------------------------------
# per-scene composite setup
# ---------------------------------------------------------------------------
class SceneRender:
    def __init__(self, sc: Scene, index: int, total: int, progress: np.ndarray):
        self.sc = sc
        self.index = index
        self.total = total
        self.progress = progress
        self.layers: list[Layer] = []
        self.bg = None
        self.accent = YELLOW
        self._build()

    # -- helpers ---------------------------------------------------------
    def _text(self, text, size, fill=WHITE, stroke=INK, sw=6, latin="Inter-Black.ttf",
              max_width=None, align="left", font="Sinhala-Bold.ttf", shadow=True):
        return render(
            text,
            Font.get(font),
            size,
            TextStyle(
                fill=fill + (255,) if len(fill) == 3 else fill,
                stroke=stroke + (255,) if len(stroke) == 3 else stroke,
                stroke_width=sw,
                align=align,
                shadow=(0, 0, 0, 165) if shadow else None,
                shadow_blur=9,
                shadow_offset=(0, 5),
            ),
            latin=Font.get(latin),
            max_width=max_width,
        )

    def _bullet(self, text, y, t_in, ok=True, size=38, x=96, color=WHITE, width=1010):
        icon = check_icon(52, ok)
        lab = self._text(text, size, color, INK, 5, "Inter-SemiBold.ttf", max_width=width,
                         shadow=False)
        row = Image.new("RGBA", (icon.width + 22 + lab.width, max(icon.height, lab.height)),
                        (0, 0, 0, 0))
        row.alpha_composite(icon, (0, (row.height - icon.height) // 2))
        row.alpha_composite(lab, (icon.width + 22, (row.height - lab.height) // 2))
        self.layers.append(Layer(row, (x, y), t_in, 0.4, (-34, 0)))

    # -- build -----------------------------------------------------------
    def _build(self) -> None:
        sc = self.sc
        self.bg = graded_image(
            sc.image or "hero-bike.jpg",
            W, H,
            lift=0.94 if sc.key == "cons" else 1.0,
            cool=0.6,
            desat=0.25 if sc.key == "cons" else 0.06,
        )
        self.scrim = vertical_scrim((W, H), start=0.30, strength=0.95, top_strength=0.62)
        self.vignette = radial_mask((W, H))

        if sc.kind == "coldopen":
            self._build_coldopen()
        elif sc.kind == "outro":
            self._build_outro()
        else:
            self._build_content()

        # persistent branding + progress
        self.brand = self._text("600cc BEAST", 30, WHITE, INK, 4, "Anton.ttf", shadow=False)

    def _build_coldopen(self) -> None:
        big1 = self._text("600cc", 190, YELLOW, INK, 12, "Anton.ttf", shadow=True)
        big2 = self._text("BEAST", 190, YELLOW, INK, 12, "Anton.ttf", shadow=True)
        fire = emoji_fire(92)
        sub = self._text("HONDA CB600F HORNET", 40, WHITE, INK, 5, "Inter-Black.ttf", shadow=False)
        tag = self._text("RIDE IT OR REGRET IT?", 60, YELLOW, INK, 8, "Anton.ttf", shadow=True)
        self.layers += [
            Layer(big1, (90, 38), 0.15, 0.55, (-60, 0)),
            Layer(big2, (96, 224), 0.34, 0.55, (-60, 0)),
            Layer(fire, (686, 240), 0.62, 0.5, (0, 30)),
            Layer(sub, (104, 452), 0.55, 0.5, (0, 34)),
            Layer(tag, (1104, 900), 0.95, 0.6, (40, 0)),
        ]

    def _build_outro(self) -> None:
        head = self._text("තව reviews ඕන නම්", 64, WHITE, INK, 7, "Inter-Black.ttf",
                          shadow=True, max_width=760)
        head2 = self._text("comment එකක් දාන්න", 64, YELLOW, INK, 7, "Inter-Black.ttf",
                           shadow=True, max_width=760)
        sub = self._text("Subscribe කරන්න අමතක කරන්න එපා", 44, WHITE, INK, 6,
                         "Inter-Black.ttf", max_width=760)
        ride = self._text("RIDE SAFE!", 110, YELLOW, INK, 10, "Anton.ttf")
        btn = Image.new("RGBA", (460, 104), (0, 0, 0, 0))
        d = ImageDraw.Draw(btn)
        rounded(d, (0, 0, 459, 103), 52, fill=(206, 22, 22, 255))
        lb = self._text("SUBSCRIBE", 44, WHITE, INK, 0, "Anton.ttf", shadow=False)
        btn.alpha_composite(lb, (44, (104 - lb.height) // 2))
        btn.alpha_composite(bell_icon(52, (255, 226, 110, 255)), (460 - 92, 26))
        self.layers += [
            Layer(head, (120, 210), 0.45, 0.5, (0, 30)),
            Layer(head2, (120, 300), 0.8, 0.5, (0, 30)),
            Layer(sub, (124, 412), 1.25, 0.5, (0, 30)),
            Layer(btn, (124, 500), 1.9, 0.55, (0, 26)),
            Layer(ride, (1210, 214), 3.4, 0.6, (40, 0)),
        ]

    def _build_content(self) -> None:
        sc = self.sc
        t0 = 0.0
        if sc.title:
            c = chip(sc.title)
            self.layers.append(Layer(c, (96, 92), t0 + 0.10, 0.42, (-40, 0)))
        if sc.hero:
            hero = self._text(sc.hero, 74, YELLOW, INK, 8, "Inter-Black.ttf", max_width=800)
            self.layers.append(Layer(hero, (92, 168), t0 + 0.22, 0.5, (-52, 0)))
            self.hero_size = hero.size

        # bullets are revealed progressively across the VO
        if sc.bullets:
            n = len(sc.bullets)
            span = max(2.2, self.sc.vo_dur * 0.82) if self.sc.vo_dur else 3.0
            step = span / max(1, n)
            y0 = 742 - (n - 1) * 66
            y0 = max(y0, 552)
            ok = sc.key != "cons"
            bw = 780 if sc.key == "engine" else 1010
            self.layers.insert(
                len(self.layers),
                Layer(bullet_scrim((W, H), y0 - 60), (0, 0), 0.0, 0.0),
            )
            for i, b in enumerate(sc.bullets):
                self._bullet(b, y0 + i * 68, self.sc.lead_in + 0.5 + i * step, ok=ok,
                             width=bw)

        if sc.key == "intro":
            self._build_intro_insert()
        if sc.key == "engine":
            self._build_stats_grid()
            self.engine_scene_gauge = True
        if sc.key == "sound" or sc.key == "sound_rev":
            self.sound_scene = True
        if sc.key == "ride":
            self.ride_scene = True
        if sc.key == "verdict":
            self.verdict_scene = True
            self._build_verdict_stats()

    def _build_intro_insert(self) -> None:
        """Picture-in-picture of the supplied thumbnail."""
        try:
            th = Image.open(IMG / "thumbnail-ref.jpg").convert("RGB")
        except FileNotFoundError:
            return
        tw = 640
        th = th.resize((tw, int(tw * th.height / th.width)), Image.LANCZOS)
        frame = Image.new("RGBA", (th.width + 16, th.height + 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(frame)
        rounded(d, (0, 0, frame.width - 1, frame.height - 1), 18, fill=YELLOW + (255,))
        inner = th.convert("RGBA")
        m = Image.new("L", th.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, th.width - 1, th.height - 1), 12, fill=255)
        frame.paste(inner, (8, 8), m)
        self.layers.append(Layer(frame, (W - frame.width - 96, 168), 1.0, 0.55, (60, 0)))

    def _build_stats_grid(self) -> None:
        sc = self.sc
        stats = sc.stats
        bw, bh, gap = 330, 132, 18
        x0 = W - 96 - (bw * 2 + gap)
        y0 = H - 96 - (bh * 2 + gap)
        for i, (val, label) in enumerate(stats):
            box = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
            d = ImageDraw.Draw(box)
            rounded(d, (0, 0, bw - 1, bh - 1), 16, fill=(10, 11, 14, 190))
            rounded(d, (0, 0, bw - 1, bh - 1), 16, outline=(255, 255, 255, 40), width=2)
            d.rounded_rectangle((0, bh - 6, bw - 1, bh - 1), radius=3, fill=YELLOW + (255,))
            v = self._text(val, 62, YELLOW, INK, 4, "Anton.ttf", shadow=False)
            l = self._text(label, 24, WHITE, INK, 0, "Inter-SemiBold.ttf", shadow=False)
            box.alpha_composite(v, (26, 18))
            box.alpha_composite(l, (28, 92))
            col, row = i % 2, i // 2
            self.layers.append(
                Layer(box, (x0 + col * (bw + gap), y0 + row * (bh + gap)),
                      self.sc.lead_in + 1.4 + i * 0.28, 0.45, (0, 30))
            )

    def _build_verdict_stats(self) -> None:
        self.score_ring_t = self.sc.lead_in + 1.6

    # -- scene-specific animated overlays --------------------------------
    def draw_extras(self, canvas: Image.Image, t: float, lt: float) -> None:
        sc = self.sc
        if sc.kind == "coldopen":
            self._draw_speedlines(canvas, t)
        if getattr(self, "sound_scene", False):
            self._draw_waveform(canvas, lt)
        if getattr(self, "verdict_scene", False):
            self._draw_score(canvas, lt)
        if getattr(self, "engine_scene_gauge", False):
            self._draw_gauge(canvas, lt)
        if getattr(self, "ride_scene", False):
            self._draw_lean(canvas, lt)

    def _draw_speedlines(self, canvas: Image.Image, t: float) -> None:
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        rng = np.random.default_rng(4)
        for i in range(14):
            y = int(rng.integers(120, H - 120))
            speed = 1500 + rng.integers(0, 2400)
            phase = (t * speed + rng.integers(0, 4000)) % 3000
            x = int(3000 - phase - 400)
            ln = int(160 + rng.integers(0, 420))
            a = int(60 + 90 * rng.random())
            d.line([(x, y), (x + ln, y)], fill=YELLOW + (a,), width=int(2 + rng.integers(0, 4)))
        canvas.alpha_composite(lay)

    def _draw_waveform(self, canvas: Image.Image, lt: float) -> None:
        env = self.progress
        lay = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        n = 64
        i0 = int(clamp(lt / max(0.01, self.sc.dur)) * (len(env) - n))
        w = W // n
        for i in range(n):
            idx = min(len(env) - 1, i0 + i)
            amp = float(env[idx])
            hgt = int(18 + amp * 210)
            x = i * w + w * 0.22
            col = YELLOW if i % 2 == 0 else (255, 236, 150)
            d.rounded_rectangle((x, 150 - hgt // 2, x + w * 0.56, 150 + hgt // 2),
                                radius=int(w * 0.28), fill=col + (215,))
        canvas.alpha_composite(lay, (0, H - 330))

    def _draw_score(self, canvas: Image.Image, lt: float) -> None:
        k = ease_out((lt - self.score_ring_t) / 1.2)
        if k <= 0:
            return
        cx, cy, r = 1560, 560, 168
        lay = Image.new("RGBA", (520, 520), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        box = (cx - 260, cy - 260, cx - 260 + 520, cy - 260 + 520)
        d.arc((60, 60, 460, 460), 130, 410, fill=(255, 255, 255, 46), width=16)
        d.arc((60, 60, 460, 460), 130, 130 + 280 * k, fill=YELLOW + (255,), width=16)
        num = self._text("8", 200, WHITE, INK, 8, "Anton.ttf", shadow=False)
        lab = self._text("/10", 40, YELLOW, INK, 4, "Inter-Black.ttf", shadow=False)
        nx = (520 - num.width) // 2 - 26
        lay.alpha_composite(num, (nx, 116))
        lay.alpha_composite(lab, (nx + num.width - 34, 300))
        canvas.alpha_composite(lay, (box[0], box[1]))

    def _draw_gauge(self, canvas: Image.Image, lt: float) -> None:
        # scripted rpm: settle, sweep, hold
        ph = clamp((lt - 1.0) / max(1.0, self.sc.vo_dur - 2.0))
        if lt < 1.0:
            rpm = 1200 / 13000
        elif ph < 0.55:
            rpm = (1200 + 10600 * ease_in_out(ph / 0.55)) / 13000
        elif ph < 0.72:
            rpm = (11800 - 600 * ease_in_out((ph - 0.55) / 0.17)) / 13000
        else:
            rpm = (11200 - 3000 * ease_in_out(clamp((ph - 0.72) / 0.28))) / 13000
        size = 340
        lay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        cx = cy = size / 2
        d.ellipse((6, 6, size - 6, size - 6), fill=(8, 9, 12, 150))
        r = size / 2 - 14
        d.arc((cx - r, cy - r, cx + r, cy + r), 140, 400, fill=(255, 255, 255, 40), width=10)
        d.arc((cx - r, cy - r, cx + r, cy + r), 140, 140 + 260 * rpm, fill=YELLOW + (255,), width=10)
        for i in range(11):
            ang = math.radians(140 + 260 * i / 10)
            x1 = cx + (r - 18) * math.cos(ang)
            y1 = cy + (r - 18) * math.sin(ang)
            x2 = cx + (r - 30) * math.cos(ang)
            y2 = cy + (r - 30) * math.sin(ang)
            d.line([(x1, y1), (x2, y2)], fill=(255, 255, 255, 130), width=3)
        ang = math.radians(140 + 260 * rpm)
        d.line([(cx, cy), (cx + (r - 40) * math.cos(ang), cy + (r - 40) * math.sin(ang))],
               fill=RED + (255,), width=6)
        d.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), fill=(255, 255, 255, 235))
        lab = self._text(f"{int(rpm * 13000 / 100) * 100:,} rpm", 30, WHITE, INK, 3,
                         "Anton.ttf", shadow=False)
        lay.alpha_composite(lab, ((size - lab.width) // 2, int(size * 0.62)))
        canvas.alpha_composite(lay, (W - size - 70, 300))

    def _draw_lean(self, canvas: Image.Image, lt: float) -> None:
        k = ease_out((lt - 1.2) / 1.4)
        if k <= 0:
            return
        ang = -38 * math.sin(math.pi * clamp(k)) if k < 1 else 0
        size = 260
        lay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        cx = cy = size / 2
        d.ellipse((18, 18, size - 18, size - 18), fill=(8, 9, 12, 150))
        d.arc((20, 20, size - 20, size - 20), 200, 340, fill=(255, 255, 255, 46), width=8)
        rad = math.radians(270 + ang)
        d.line([(cx, cy), (cx + 96 * math.cos(rad), cy + 96 * math.sin(rad))],
               fill=CYAN + (255,), width=8)
        d.ellipse((cx - 10, cy - 10, cx + 10, cy + 10), fill=WHITE + (230,))
        lab = self._text("LEAN", 26, CYAN, INK, 3, "Anton.ttf", shadow=False)
        lay.alpha_composite(lab, ((size - lab.width) // 2, size - 52))
        canvas.alpha_composite(lay, (W - size - 90, 300))


# ---------------------------------------------------------------------------
# frame compositor
# ---------------------------------------------------------------------------
class Compositor:
    def __init__(self):
        self.frame_index = 0
        self._prog_cache = None
        self.scenes = build_timeline()
        self.total = sum(s.dur for s in self.scenes)
        self.renders: list[SceneRender] = []
        for i, sc in enumerate(self.scenes):
            prog = self._envelope(sc.vo)
            self.renders.append(SceneRender(sc, i, len(self.scenes), prog))
        self.black_rgb = Image.new("RGB", (W, H), (0, 0, 0))

    @staticmethod
    def _envelope(name: str | None) -> np.ndarray:
        if not name:
            rng = np.random.default_rng(2)
            return np.clip(rng.random(200) * 0.25 + 0.2, 0, 1)
        from audio_design import ffmpeg

        path = VO / name
        pcm = subprocess.run(
            [ffmpeg(), "-v", "quiet", "-i", str(path), "-ac", "1", "-ar", "8000",
             "-f", "s16le", "-"],
            capture_output=True,
        ).stdout
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
        win = 400  # 50 ms
        n = len(x) // win
        env = np.array([np.sqrt(np.mean(x[i * win:(i + 1) * win] ** 2)) for i in range(n)])
        env = env / (env.max() + 1e-6)
        return np.clip(env**0.72 * 1.08, 0, 1)

    def scene_at(self, t: float) -> tuple[SceneRender, float]:
        for r in self.renders:
            if t < r.sc.start + r.sc.dur - 1e-6:
                return r, t - r.sc.start
        r = self.renders[-1]
        return r, t - r.sc.start

    def _warm(self, sr: SceneRender) -> Image.Image:
        """Static plate with grade + scrim + vignette, computed once per scene."""
        if getattr(sr, "_plate", None) is None:
            base = sr.bg.convert("RGBA")
            base.alpha_composite(sr.scrim)
            base.alpha_composite(left_scrim((W, H), y_start=240 if sr.sc.kind != "coldopen" else 380))
            base.alpha_composite(sr.vignette)
            sr._plate = base
            grain = np.random.default_rng(7).integers(0, 255, (H // 3, W // 3), dtype=np.uint8)
            g = Image.fromarray(grain, "L").resize((W, H), Image.NEAREST).convert("RGBA")
            g.putalpha(14)
            sr._grain = g
            # darken gradient by scene type
            shadow = np.zeros((H, W, 4), dtype=np.uint8)
            shadow[..., 3] = 80 if sr.sc.kind == "coldopen" else 60
            sr._grain2 = None
        return sr._plate

    def frame(self, t: float) -> Image.Image:
        sr, lt = self.scene_at(t)
        sc = sr.sc
        u = clamp(lt / sc.dur)

        # ---- Ken Burns background -------------------------------------
        bg = sr.bg
        zoom = 1.0 + 0.055 * u if sc.kind != "coldopen" else 1.0 + 0.11 * u
        pan_x = 0.0
        if sc.key in ("engine", "cons"):
            pan_x = -0.35 * u
        cw, ch = bg.width / zoom, bg.height / zoom
        max_x = bg.width - cw
        px = clamp(0.5 * (bg.width - cw) + pan_x * max_x * 0.5, 0, max_x)
        py = clamp(0.5 * (bg.height - ch) - 0.08 * u * (bg.height - ch), 0, bg.height - ch)
        plate = bg.crop((int(px), int(py), int(px + cw), int(py + ch))).resize(
            (W, H), Image.BILINEAR, reducing_gap=2.0
        )
        self._warm(sr)
        canvas = plate.convert("RGBA")
        canvas.alpha_composite(sr._plate)
        # subtle film grain, alternating frames so it shimmers
        if self.frame_index % 2 == 0:
            canvas.alpha_composite(sr._grain)

        # ---- layers ---------------------------------------------------
        for lay in sr.layers:
            lay.draw(canvas, lt)
        sr.draw_extras(canvas, t, lt)

        # ---- persistent UI --------------------------------------------
        if sc.kind not in ("coldopen", "outro"):
            canvas.alpha_composite(sr.brand, (W - sr.brand.width - 96, 92))
            self._progress(canvas, t)

        # ---- scene transition dip -------------------------------------
        a = 0.0
        for edge in (0.0, 1.0):
            d = abs(u - edge) if edge == 0.0 else (1 - u)
            a = max(a, clamp(1 - d / (0.26 / max(0.001, sc.dur))) ** 1.2) if sc.dur > 0 else a
        if sc.kind == "coldopen":
            a = max(a, clamp(1 - lt / 0.4))
        if sc.kind == "outro":
            a = max(a, clamp((lt - (sc.dur - 1.4)) / 1.4))
        rgb = canvas.convert("RGB")
        if a > 0.01:
            rgb = Image.blend(rgb, self.black_rgb, min(1.0, a))
        self.frame_index += 1
        return rgb

    def _grain(self, canvas: Image.Image) -> None:
        rng = np.random.default_rng(self.frame_index)
        noise = rng.integers(0, 255, (H // 3, W // 3), dtype=np.uint8)
        g = Image.fromarray(noise, "L").resize((W, H), Image.NEAREST).convert("RGBA")
        g.putalpha(14)
        canvas.alpha_composite(g)

    def _progress(self, canvas: Image.Image, t: float) -> None:
        frac = clamp(t / self.total)
        x = int(W * frac)
        key = x // 8
        cached = getattr(self, "_prog_cache", None)
        if cached is None or cached[0] != key:
            ov = Image.new("RGBA", (W + 120, 10), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.rectangle((0, 0, W, 6), fill=(255, 255, 255, 34))
            d.rectangle((0, 0, x, 6), fill=YELLOW + (235,))
            d.rectangle((max(0, x - 90), 0, x, 6), fill=(255, 245, 200, 90))
            self._prog_cache = (key, ov)
        else:
            ov = cached[1]
        canvas.alpha_composite(ov, (0, H - 7))


def main() -> None:
    c = Compositor()
    out = Path(__file__).resolve().parent.parent / "build" / "preview"
    out.mkdir(parents=True, exist_ok=True)
    marks = [1.7, 10.0, 40.0, 60.0, 92.0, 108.0, 130.0, 170.0, 200.0, 220.0, 230.0, 250.0]
    for t in marks:
        c.frame_index = int(t * FPS)
        im = c.frame(t)
        im.save(out / f"frame_{t:06.2f}.png")
        print("wrote", out / f"frame_{t:06.2f}.png")


if __name__ == "__main__":
    main()
