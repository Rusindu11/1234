"""Generate SRT captions (Sinhala + optional English track).

Timings come from the real narration clips; within a clip each sentence is
allocated screen time in proportion to its character count, which tracks
Sinhala speech rate closely enough for burned-in style captions.
"""

from __future__ import annotations

import re
from pathlib import Path

from script_text import VOICE_LINES
from timeline import ROOT, VO, build_timeline

OUT_SI = ROOT / "Honda-CB600F-Hornet-Review-Sinhala.srt"
OUT_EN = ROOT / "Honda-CB600F-Hornet-Review-English.srt"

CUE_CHARS = 68


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def wrap(chunk: str, limit: int = CUE_CHARS) -> str:
    """Greedy 2-line wrap around the middle of the sentence."""
    if len(chunk) <= limit:
        return chunk
    words = chunk.split(" ")
    best, best_cost = None, 1e9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) > limit or len(b) > limit:
            continue
        cost = abs(len(a) - len(b))
        if cost < best_cost:
            best, best_cost = (a, b), cost
    if best:
        return best[0] + "\n" + best[1]
    # very long sentence: split into three visual lines
    out, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if cur and len(cand) > limit:
            out.append(cur)
            cur = w
        else:
            cur = cand
    out.append(cur)
    return "\n".join(out)


def tstamp(x: float) -> str:
    ms = int(round(x * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build(lang: str) -> list[tuple[float, float, str]]:
    scenes = build_timeline()
    cues: list[tuple[float, float, str]] = []
    for sc in scenes:
        if not sc.vo:
            continue
        lines = VOICE_LINES[sc.vo]
        text = lines["si" if lang == "si" else "en"]
        sent = split_sentences(text)
        if not sent:
            continue
        weights = [max(12, len(s)) for s in sent]
        total_w = sum(weights)
        t = sc.start + sc.lead_in
        span = sc.vo_dur
        for s, w in zip(sent, weights):
            d = span * w / total_w
            cues.append((t, t + d, wrap(s)))
            t += d
    return cues


def write(cues, path: Path) -> None:
    out = []
    for i, (a, b, txt) in enumerate(cues, start=1):
        out.append(f"{i}\n{tstamp(a)} --> {tstamp(b)}\n{txt}\n")
    path.write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    si = build("si")
    en = build("en")
    write(si, OUT_SI)
    write(en, OUT_EN)
    print(f"{len(si)} Sinhala cues -> {OUT_SI.name}")
    print(f"{len(en)} English cues -> {OUT_EN.name}")
