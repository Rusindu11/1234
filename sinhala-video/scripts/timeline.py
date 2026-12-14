"""Timeline + on-screen copy for the Honda CB600F Hornet review (Sinhala).

All timings are derived from the real narration clips, so the visuals follow
the voice rather than the other way round.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VO = ROOT / "audio" / "vo"
BUILD = ROOT / "build"

FPS = 30
W, H = 1920, 1080


def probe(path: Path) -> float:
    """Duration in seconds, read from ffmpeg's stderr banner."""
    out = subprocess.run(
        [__import__("audio_design").ffmpeg(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    ).stderr
    for line in out.splitlines():
        if "Duration:" in line:
            hh, mm, ss = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(hh) * 3600 + int(mm) * 60 + float(ss)
    raise RuntimeError(f"cannot read duration of {path}")


@dataclass
class Scene:
    key: str
    vo: str | None
    title: str          # small chapter label (Sinhala)
    hero: str | None    # big headline (Sinhala)
    image: str | None
    lead_in: float = 0.0    # silence/beat before VO starts
    tail: float = 0.0       # extra frame time after VO ends
    kind: str = "content"
    bullets: list[str] = field(default_factory=list)
    stats: list[tuple[str, str]] = field(default_factory=list)

    # filled in at build time
    start: float = 0.0
    dur: float = 0.0
    vo_dur: float = 0.0


SCENES: list[Scene] = [
    Scene(
        key="coldopen",
        vo=None,
        title="",
        hero="",
        image="hero-bike.jpg",
        kind="coldopen",
    ),
    Scene(
        key="intro",
        vo="01-intro.mp3",
        title="හැඳින්වීම",
        hero="Honda CB600F Hornet",
        image="hero-bike.jpg",
        lead_in=0.9,
        tail=0.5,
        bullets=[
            "599cc naked street bike",
            "ලංකාවේ ජනප්‍රියම තේරීමක්",
        ],
    ),
    Scene(
        key="engine",
        vo="02-engine.mp3",
        title="එන්ජිම සහ ස්පෙක්ස්",
        hero="599cc Inline-Four",
        image="engine-closeup.jpg",
        lead_in=0.5,
        tail=0.6,
        stats=[
            ("102", "HP @ 12,000 rpm"),
            ("63.5", "Nm @ 10,500 rpm"),
            ("230", "km/h top speed"),
            ("3.5", "sec 0-100 km/h"),
        ],
        bullets=[
            "CBR600RR එන්ජිම, street එකට tune කරපු",
            "Aluminium mono-backbone frame",
            "19L tank, 800mm seat height",
        ],
    ),
    Scene(
        key="sound",
        vo="03-sound-a.mp3",
        title="සවුන්ඩ් එක",
        hero="Start It Up",
        image="exhaust-rev.jpg",
        lead_in=0.4,
        tail=0.3,
    ),
    Scene(
        key="sound_rev",
        vo="04-sound-b.mp3",
        title="11,000 rpm",
        hero="That Inline-Four Scream",
        image="exhaust-rev.jpg",
        lead_in=0.4,
        tail=1.2,
    ),
    Scene(
        key="ride",
        vo="05-ride.mp3",
        title="රයිඩ් එක",
        hero="How Does It Ride?",
        image="ride-corner.jpg",
        lead_in=0.4,
        tail=0.5,
        bullets=[
            "Light steering, upright seating",
            "Corner එකේ confidence, හැබැයි soft fork",
            "Highway එකේ wind protection නෑ",
        ],
    ),
    Scene(
        key="pros",
        vo="06-pros.mp3",
        title="හොඳ දේවල්",
        hero="The Good",
        image="city-night.jpg",
        lead_in=0.4,
        tail=0.5,
        bullets=[
            "Power එක: 102 hp ඇත්තටම දැනෙනවා",
            "Look එක: naked bike proportions",
            "Handling එක: light, playful",
            "Reliability එක: Honda inline-four",
            "Sound එක: හැම rev එකක්ම reward එකක්",
        ],
    ),
    Scene(
        key="cons",
        vo="07-cons.mp3",
        title="අඩුපාඩු",
        hero="The Bad",
        image="verdict-moody.jpg",
        lead_in=0.4,
        tail=0.5,
        bullets=[
            "Fuel: නගරයේ 10-13 km/L",
            "Maintenance: inline-four, ගාස්තු වැඩියි",
            "Spare parts: ලංකාවේ සොයාගන්න අමාරු",
            "Wind protection නෑ, fork එක soft",
        ],
    ),
    Scene(
        key="verdict",
        vo="08-verdict.mp3",
        title="තීරණය",
        hero="වටිනවාද?",
        image="verdict-moody.jpg",
        lead_in=0.5,
        tail=0.8,
        stats=[("8", "out of 10")],
        bullets=["Daily ride එකට හොඳ bike එකක්"],
    ),
    Scene(
        key="outro",
        vo=None,
        title="",
        hero="",
        image="hero-bike.jpg",
        kind="outro",
    ),
]


def build_timeline() -> list[Scene]:
    t = 0.0
    for sc in SCENES:
        if sc.kind == "coldopen":
            sc.vo_dur = 0.0
            sc.dur = 3.4
        elif sc.kind == "outro":
            sc.vo_dur = 0.0
            sc.dur = 12.0
        else:
            sc.vo_dur = probe(VO / sc.vo)
            sc.dur = round(sc.vo_dur + sc.lead_in + sc.tail, 3)
        sc.start = round(t, 3)
        t += sc.dur
    return SCENES


if __name__ == "__main__":
    total = 0
    for sc in build_timeline():
        print(f"{sc.key:12s} start={sc.start:7.2f} dur={sc.dur:6.2f} vo={sc.vo_dur:6.2f}")
        total += sc.dur
    print("total", round(total, 2))
    BUILD.mkdir(exist_ok=True)
    (BUILD / "timeline.json").write_text(
        json.dumps(
            [
                {
                    "key": s.key,
                    "start": s.start,
                    "dur": s.dur,
                    "vo": s.vo,
                    "vo_dur": s.vo_dur,
                    "lead_in": s.lead_in,
                    "title": s.title,
                    "hero": s.hero,
                    "kind": s.kind,
                }
                for s in SCENES
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
