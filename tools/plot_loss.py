#!/usr/bin/env python3
"""
Render weights/loss.csv as a dependency-free SVG chart (docs/loss-curve.svg).
"""

import csv
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "weights", "loss.csv")
OUT = os.path.join(ROOT, "docs", "loss-curve.svg")


def main():
    rows = []
    with open(CSV, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append((int(r["step"]), float(r["train_loss"]), float(r["val_loss"])))
    if not rows:
        raise SystemExit("loss.csv is empty")

    W, H = 720, 300
    pad_l, pad_r, pad_t, pad_b = 46, 16, 18, 34
    xs = [r[0] for r in rows]
    ys = [v for r in rows for v in (r[1], r[2])]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys) * 0.95, max(ys) * 1.02

    sx = lambda v: pad_l + (v - x0) / max(1, x1 - x0) * (W - pad_l - pad_r)
    sy = lambda v: H - pad_b - (v - y0) / max(1e-9, y1 - y0) * (H - pad_t - pad_b)

    def path(idx):
        pts = " ".join(f"{'M' if i == 0 else 'L'}{sx(r[0]):.1f},{sy(r[idx]):.1f}"
                       for i, r in enumerate(rows))
        return pts

    # y grid
    grid = []
    for i in range(5):
        v = y0 + (y1 - y0) * i / 4
        y = sy(v)
        grid.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{W-pad_r}" y2="{y:.1f}" stroke="#232735" stroke-width="1"/>')
        grid.append(f'<text x="{pad_l-8}" y="{y+4:.1f}" fill="#8b90a6" font-size="10" '
                    f'font-family="monospace" text-anchor="end">{v:.2f}</text>')
    for i in range(5):
        v = x0 + (x1 - x0) * i / 4
        grid.append(f'<text x="{sx(v):.1f}" y="{H-14}" fill="#8b90a6" font-size="10" '
                    f'font-family="monospace" text-anchor="middle">{int(v)}</text>')

    area = (f"M{sx(rows[0][0]):.1f},{sy(rows[0][1]):.1f} " +
            " ".join(f"L{sx(r[0]):.1f},{sy(r[1]):.1f}" for r in rows[1:]) +
            f" L{sx(x1):.1f},{H-pad_b} L{sx(x0):.1f},{H-pad_b} Z")

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <defs>
    <linearGradient id="fill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#22d3a5" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#22d3a5" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect width="{W}" height="{H}" fill="#12141c" rx="12"/>
  {''.join(grid)}
  <path d="{area}" fill="url(#fill)"/>
  <path d="{path(2)}" fill="none" stroke="#ffb347" stroke-width="2" stroke-linejoin="round"/>
  <path d="{path(1)}" fill="none" stroke="#22d3a5" stroke-width="2" stroke-linejoin="round"/>
  <text x="{pad_l}" y="{pad_t-4}" fill="#e8eaf2" font-size="11" font-family="monospace">
    val loss (orange) · train loss (green) · x = step
  </text>
</svg>'''
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"wrote {os.path.relpath(OUT, ROOT)} ({len(rows)} points)")


if __name__ == "__main__":
    main()
