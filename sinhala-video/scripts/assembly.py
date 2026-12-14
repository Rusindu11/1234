"""Assemble the finished MP4.

1. build the timeline from the narration clips
2. render every frame with Compositor and pipe to ffmpeg (libx264)
3. build the soundtrack: narration + procedural engine/sfx/music
4. mux, loudness-normalise, write chapters + subtitles
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio_design as ad
from render_engine import Compositor
from timeline import BUILD, FPS, H, ROOT, SCENES, VO, W, build_timeline

OUT = ROOT / "Honda-CB600F-Hornet-Review-Sinhala.mp4"

# ---------------------------------------------------------------------------
# picture
# ---------------------------------------------------------------------------
def render_video(path: Path, start: float = 0.0, end: float | None = None,
                 scale: int = 1) -> None:
    t0 = time.time()
    comp = Compositor()
    total = comp.total if end is None else min(end, comp.total)
    f0 = int(round(start * FPS))
    f1 = int(round(total * FPS))
    out_w, out_h = W // scale, H // scale
    cmd = [
        ad.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-an",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",
        "-x264-params", "keyint=60:min-keyint=30:scenecut=0",
        "-movflags", "+faststart",
    ]
    if scale != 1:
        cmd += ["-vf", f"scale={out_w}:{out_h}:flags=lanczos"]
    cmd.append(str(path))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin
    for i in range(f0, f1):
        frame = comp.frame(i / FPS)
        proc.stdin.write(frame.tobytes())
        if i % 150 == 0:
            el = time.time() - t0
            print(f"  frame {i}/{f1}  {el:5.1f}s  ({i - f0 + 1}/{(f1 - f0)} )", flush=True)
    proc.stdin.close()
    proc.wait()
    if proc.returncode:
        raise SystemExit("ffmpeg failed while encoding frames")
    print(f"video written: {path}  ({time.time() - t0:.1f}s)")


# ---------------------------------------------------------------------------
# sound
# ---------------------------------------------------------------------------
SR = ad.SR


def _place(track: np.ndarray, clip: np.ndarray, at: float, gain: float = 1.0) -> None:
    i = int(at * SR)
    if i >= len(track):
        return
    n = min(len(clip), len(track) - i)
    if n <= 0:
        return
    track[i:i + n] += clip[:n] * gain


def _voice_events(text: str) -> tuple[float, float]:
    """(peak, rms) of a mono float track"""
    return float(np.max(np.abs(text))), float(np.sqrt(np.mean(text**2)))


def build_audio(path: Path) -> None:
    scenes = build_timeline()
    total = scenes[-1].start + scenes[-1].dur
    n = int((total + 1.0) * SR)

    # ---------------- narration ----------------
    voice = np.zeros(n)
    for sc in scenes:
        if not sc.vo:
            continue
        pcm = subprocess.run(
            [ad.ffmpeg(), "-v", "quiet", "-i", str(VO / sc.vo), "-ac", "1", "-ar", str(SR),
             "-f", "f32le", "-"],
            capture_output=True,
        ).stdout
        x = np.frombuffer(pcm, dtype=np.float32).copy()
        # tame sibilance / de-ess + gentle presence lift
        x = ad.highpass(x, 85)
        x = x / (np.max(np.abs(x)) + 1e-9) * 0.92
        _place(voice, x, sc.start + sc.lead_in, 1.0)
    voice = ad.fade(voice, 0.0, 0.0)

    # ---------------- music ----------------
    music = ad.music_bed(total + 1.0, bpm=90, key=41, intensity=1.0)
    music = np.pad(music, (0, max(0, n - len(music))))[:n]

    # ---------------- engine + sfx ----------------
    fx = np.zeros(n)
    by_key = {sc.key: sc for sc in scenes}

    co = by_key["coldopen"]
    _place(fx, ad.normalise(ad.impact(), 0.9), 0.05, 0.85)
    _place(fx, ad.normalise(ad.whoosh(0.8) + np.pad(ad.whoosh(0.8, 42), (3000, 0))[: int(0.8 * SR)], 0.5), 0.2, 0.55)
    _place(fx, ad.normalise(ad.riser(co.dur - 1.4), 0.6), 0.9, 0.5)

    intro = by_key["intro"]
    _place(fx, ad.normalise(ad.flyby(3.2, 63), 0.5), intro.start + 0.6, 0.35)

    eng = by_key["engine"]
    _place(fx, ad.normalise(ad.idle(6.0, 1150, 5), 0.30), eng.start + 0.4, 0.55)
    _place(fx, ad.normalise(ad.flyby(4.4, 64), 0.55), eng.start + eng.dur - 6.0, 0.5)
    _place(fx, ad.normalise(ad.tick(2400, 0.06), 0.35), eng.start + 1.35, 0.3)
    _place(fx, ad.normalise(ad.tick(2400, 0.06, 72), 0.35), eng.start + 1.62, 0.3)
    _place(fx, ad.normalise(ad.tick(2400, 0.06, 73), 0.35), eng.start + 1.90, 0.3)
    _place(fx, ad.normalise(ad.impact(12), 0.5), eng.start + 2.55, 0.4)

    snd = by_key["sound"]
    start_up = ad.normalise(ad.start_up(), 0.75)
    _place(fx, start_up, snd.start + 0.6, 0.55)
    _place(fx, ad.normalise(ad.idle(snd.dur - 3.0, 1180, 6), 0.34), snd.start + 0.6 + len(start_up) / SR, 0.5)

    rev = by_key["sound_rev"]
    _place(fx, ad.normalise(ad.rev_up(rev.dur + 2.5), 0.85), rev.start + 0.25, 0.62)
    _place(fx, ad.normalise(ad.flyby(3.4, 65), 0.6), rev.start + rev.dur - 1.2, 0.45)

    ride = by_key["ride"]
    _place(fx, ad.normalise(ad.flyby(5.0, 66), 0.5), ride.start + 1.0, 0.42)
    _place(fx, ad.normalise(ad.brake_squeal(1.1), 0.35), ride.start + 12.5, 0.32)
    _place(fx, ad.normalise(ad.flyby(4.4, 67), 0.45), ride.start + ride.dur - 5.5, 0.40)

    pros = by_key["pros"]
    _place(fx, ad.normalise(ad.whoosh(0.9, 44), 0.55), pros.start + 0.15, 0.5)
    _place(fx, ad.normalise(ad.flyby(4.0, 68), 0.45), pros.start + pros.dur - 5.0, 0.40)

    cons = by_key["cons"]
    _place(fx, ad.normalise(ad.impact(13), 0.55), cons.start + 0.1, 0.42)
    _place(fx, ad.normalise(ad.idle(3.0, 1100, 8), 0.25), cons.start + cons.dur - 3.4, 0.35)

    ver = by_key["verdict"]
    _place(fx, ad.normalise(ad.impact(14), 0.7), ver.start + 0.15, 0.6)
    _place(fx, ad.normalise(ad.idle(4.0, 1150, 9), 0.28), ver.start + ver.dur - 5.0, 0.4)

    outr = by_key["outro"]
    _place(fx, ad.normalise(ad.impact(15), 0.7), outr.start + 0.05, 0.6)
    _place(fx, ad.normalise(ad.riser(2.6, 52), 0.5), outr.start + 0.4, 0.45)
    _place(fx, ad.normalise(ad.flyby(4.0, 69), 0.45), outr.start + 3.2, 0.42)

    # ---------------- duck music under narration ----------------
    duck = render_ducking(voice, n, SR)
    music = music * duck * 0.95
    fx = fx * (0.35 + 0.65 * duck)  # keep engine audible in the breaks

    mix = voice * 1.0 + music * 0.30 + fx * 0.55
    mix = ad.lowpass(mix, 17000)
    mix = np.tanh(mix * 1.05) * 0.92
    mix = ad.normalise(mix, 0.94)
    mix = ad.fade(mix, 0.35, 1.4)

    wav = BUILD / "mix_raw.wav"
    ad.write_wav(wav, mix.astype(np.float32))

    # loudness normalise to YouTube-ish -14 LUFS
    cmd = [
        ad.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(wav),
        "-af", "loudnorm=I=-14:TP=-1.0:LRA=9,aresample=48000",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(path),
    ]
    subprocess.run(cmd, check=True)
    print("audio written:", path)


def render_ducking(voice: np.ndarray, n: int, sr: int) -> np.ndarray:
    """Simple lookahead-free envelope follower -> gain curve (0..1)."""
    win = int(0.05 * sr)
    m = len(voice) // win
    env = np.sqrt(np.mean(voice[: m * win].reshape(m, win) ** 2, axis=1))
    env = env / (np.percentile(env, 97) + 1e-9)
    env = np.clip(env, 0, 1) ** 0.7
    # smooth attack/release
    a_att, a_rel = 0.35, 0.06
    sm = np.empty_like(env)
    acc = 0.0
    for i, v in enumerate(env):
        k = a_att if v > acc else a_rel
        acc += k * (v - acc)
        sm[i] = acc
    sm = np.interp(np.arange(n), np.arange(m) * win, sm)
    return np.clip(1.0 - 0.55 * sm, 0.0, 1.0)


# ---------------------------------------------------------------------------
# side files
# ---------------------------------------------------------------------------
def write_side_files(total: float) -> None:
    scenes = build_timeline()

    def ts(x: float) -> str:
        return f"{int(x // 60):02d}:{int(x % 60):02d}"

    lines = ["# Honda CB600F Hornet — Sinhala Review", "",
             f"Duration: {ts(total)}  •  1920x1080  •  30 fps", "", "## Chapters", ""]
    for sc in scenes:
        label = sc.title or {"coldopen": "Intro", "outro": "Outro"}.get(sc.key, sc.key)
        lines.append(f"- {ts(sc.start)} — {label}")
    (ROOT / "CHAPTERS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    chapters = []
    for i, sc in enumerate(scenes):
        label = sc.title or {"coldopen": "Intro", "outro": "Outro"}.get(sc.key, sc.key)
        chapters.append({"start": int(sc.start * 1000), "title": label})
    (ROOT / "chapters.json").write_text(json.dumps(chapters, ensure_ascii=False, indent=2),
                                        encoding="utf-8")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    BUILD.mkdir(parents=True, exist_ok=True)
    video = BUILD / "video.mp4"
    audio = BUILD / "audio.m4a"
    if mode in ("all", "video"):
        build_timeline()
        render_video(video)
    if mode in ("all", "audio"):
        build_audio(audio)
    if mode in ("all", "mux"):
        total = sum(s.dur for s in build_timeline())
        subprocess.run([
            ad.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video), "-i", str(audio),
            "-c:v", "copy", "-c:a", "copy", "-shortest",
            "-movflags", "+faststart", str(OUT),
        ], check=True)
        write_side_files(total)
        print("final:", OUT)


if __name__ == "__main__":
    main()
