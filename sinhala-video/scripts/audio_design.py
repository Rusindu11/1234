"""Procedural audio for the Hornet review: engine sounds, music bed, SFX.

Everything is synthesised with numpy (the sandbox has no sample libraries),
then mixed with ffmpeg. The inline-four engine is an additive model with
per-cylinder harmonic variation plus a resonant exhaust body, which gets
convincingly close to a 599cc four.
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 48000
ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# dsp helpers
# ---------------------------------------------------------------------------
def midi_to_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def fft_filter(x: np.ndarray, gain_fn) -> np.ndarray:
    """Filter x in the frequency domain with gain_fn(freqs) -> gains."""
    n = len(x)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    return np.fft.irfft(spec * gain_fn(freqs), n)


def bandpass(x: np.ndarray, lo: float, hi: float, order: float = 2.0) -> np.ndarray:
    def g(f):
        gl = 1 / (1 + (lo / np.maximum(f, 1e-6)) ** (2 * order))
        gh = 1 / (1 + (f / hi) ** (2 * order))
        return gl * gh

    return fft_filter(x, g)


def lowpass(x: np.ndarray, cutoff: float, order: float = 2.0) -> np.ndarray:
    return fft_filter(x, lambda f: 1 / (1 + (f / cutoff) ** (2 * order)))


def highpass(x: np.ndarray, cutoff: float, order: float = 2.0) -> np.ndarray:
    return fft_filter(x, lambda f: 1 / (1 + (cutoff / np.maximum(f, 1e-6)) ** (2 * order)))


def normalise(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x)))
    return x / m * peak if m > 1e-9 else x


def fade(x: np.ndarray, in_s: float = 0.0, out_s: float = 0.0) -> np.ndarray:
    x = x.copy()
    n = len(x)
    if in_s > 0:
        k = min(n, int(in_s * SR))
        x[:k] *= np.linspace(0, 1, k) ** 1.5
    if out_s > 0:
        k = min(n, int(out_s * SR))
        x[-k:] *= np.linspace(1, 0, k) ** 1.5
    return x


# ---------------------------------------------------------------------------
# engine
# ---------------------------------------------------------------------------
def engine_block(
    dur: float,
    rpm_start: float,
    rpm_end: float,
    load: float = 1.0,
    seed: int = 3,
    cylinders: int = 4,
    ramp: str = "smooth",
) -> np.ndarray:
    """Additive inline-four note sweeping rpm_start -> rpm_end."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    if ramp == "smooth":
        shape = 0.5 - 0.5 * np.cos(np.pi * u)
    elif ramp == "up":
        shape = u ** 1.6
    elif ramp == "down":
        shape = 1 - u**0.7
    else:
        shape = u
    rpm = rpm_start + (rpm_end - rpm_start) * shape
    f_fire = rpm / 60.0 * (cylinders / 2.0)
    phase = 2 * np.pi * np.cumsum(f_fire) / SR

    out = np.zeros(n)
    for cyl in range(cylinders):
        p = phase + 2 * np.pi * cyl / cylinders + rng.uniform(0, 0.4)
        g = 0.74 + 0.26 * rng.random()
        for h, amp in enumerate([1.0, 0.66, 0.48, 0.33, 0.22, 0.15, 0.10], start=1):
            out += (amp * g / h**0.30) * np.sin(h * p + rng.uniform(0, 6.28))
        out += 0.12 * g * np.sin(0.5 * p)  # half-order thump

    # exhaust rasp: noise shaped by an rpm-tracking lowpass
    noise = rng.standard_normal(n)
    lo = lowpass(noise, 900 + 2600 * load)
    mid = bandpass(noise, 700, 2800)
    out += 0.85 * lo + 0.30 * mid

    out = np.tanh(out * (1.2 + 0.9 * load)) * 0.72
    return out


def idle(dur: float, rpm: float = 1200, seed: int = 5, wobble: float = 0.02) -> np.ndarray:
    rng = np.random.default_rng(seed)
    lfo = 1 + wobble * np.sin(2 * np.pi * 0.7 * np.arange(int(dur * SR)) / SR)
    x = engine_block(dur, rpm, rpm * 1.01, 0.18, seed)
    return normalise(x * fade(x, 0.03, 0.05), 0.55) * lfo


def start_up(seed: int = 21, starter: bool = True) -> np.ndarray:
    """Starter cranking, engine catches, settles to idle (~3s)."""
    rng = np.random.default_rng(seed)
    parts = []
    if starter:
        dur = 1.0
        n = int(dur * SR)
        t = np.arange(n) / SR
        rpm = 170 + 330 * (t / dur) ** 0.6
        phase = 2 * np.pi * np.cumsum(rpm / 60 * 2) / SR
        crank = sum(np.sin(h * phase) / h for h in (1, 2, 3))
        whine = 0.28 * np.sin(2 * np.pi * np.cumsum(rpm / 60 * 6.0) / SR)
        whirr = 0.10 * bandpass(rng.standard_normal(n), 400, 1800)
        parts.append(np.tanh((crank * 0.65 + whine + whirr) * 1.5) * 0.75)
    parts.append(normalise(engine_block(0.5, 850, 1500, 1.0, seed), 0.85))
    parts.append(normalise(engine_block(1.5, 1500, 1215, 0.25, seed + 1), 0.6))
    return np.concatenate(parts)


def rev_up(dur: float = 7.0, seed: int = 11) -> np.ndarray:
    """Stationary rev: settle at idle, blip to redline, settle again."""
    a = normalise(engine_block(1.0, 1200, 1215, 0.2, seed), 0.55)
    b = normalise(engine_block(1.1, 1215, 11800, 1.0, seed + 1, ramp="up"), 0.92)
    c = normalise(engine_block(1.2, 11800, 11800 * 0.995, 0.9, seed + 2), 0.85)
    d = normalise(engine_block(1.5, 11000, 1250, 0.8, seed + 3, ramp="down"), 0.8)
    rest = max(0.2, dur - 4.8)
    e = normalise(engine_block(rest, 1250, 1205, 0.2, seed + 4), 0.55)
    return np.concatenate([a, b, c, d, e])


def flyby(dur: float = 4.0, seed: int = 61) -> np.ndarray:
    """Doppler-ish pass-by: rises in level and pitch, then away."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    u = np.linspace(0, 1, n)
    rpm = 6000 + 4200 * np.sin(np.pi * u) ** 1.2
    f_fire = rpm / 60.0 * 2
    phase = 2 * np.pi * np.cumsum(f_fire) / SR
    out = np.zeros(n)
    for cyl in range(4):
        p = phase + 2 * np.pi * cyl / 4
        for h, amp in enumerate([1.0, 0.6, 0.4, 0.25, 0.15], start=1):
            out += amp / h**0.3 * np.sin(h * p + rng.uniform(0, 6.28))
    out += 0.7 * bandpass(rng.standard_normal(n), 900, 3200)
    d = np.abs(u - 0.5) * 2
    env = 0.25 + 0.75 * (1 - d) ** 1.6
    env *= np.minimum(1, u / 0.08) * np.minimum(1, (1 - u) / 0.12)
    return normalise(np.tanh(out * 1.5) * env, 0.85)


# ---------------------------------------------------------------------------
# sfx
# ---------------------------------------------------------------------------
def whoosh(dur: float = 0.6, seed: int = 41, bright: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    x = bandpass(rng.standard_normal(n), 300, 4500 * bright)
    u = np.linspace(0, 1, n)
    env = (u**1.8) * np.exp(-u * 4.5)
    return normalise(x * env, 0.6)


def riser(dur: float = 3.0, seed: int = 51) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    noise = bandpass(rng.standard_normal(n), 500, 7000)
    u = np.linspace(0, 1, n)
    tone = 0.30 * np.sin(2 * np.pi * np.cumsum(180 * 2 ** (3.2 * u)) / SR)
    return normalise((noise * 1.3 + tone) * (u**2.4), 0.7)


def impact(seed: int = 9) -> np.ndarray:
    n = int(1.4 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    body = np.sin(2 * np.pi * 52 * t) * np.exp(-t * 4.2)
    thud = np.sin(2 * np.pi * 118 * t) * np.exp(-t * 9)
    crack = rng.standard_normal(n) * np.exp(-t * 42) * 0.4
    return normalise(np.tanh((body + 0.55 * thud + crack) * 1.5), 0.95)


def tick(freq: float = 1800, dur: float = 0.05, seed: int = 71) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    return normalise(np.sin(2 * np.pi * freq * t) * np.exp(-t * 90) +
                     0.4 * rng.standard_normal(n) * np.exp(-t * 160), 0.5)


def brake_squeal(dur: float = 1.2, seed: int = 81) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 1500 + 120 * np.sin(2 * np.pi * 6 * t)
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR)
    hiss = bandpass(rng.standard_normal(n), 2000, 7000)
    env = np.minimum(1, t / 0.15) * np.exp(-t * 1.6)
    return normalise((tone * 0.5 + hiss * 0.6) * env, 0.45)


# ---------------------------------------------------------------------------
# music
# ---------------------------------------------------------------------------
def music_bed(
    dur: float,
    bpm: float = 90,
    key: int = 41,
    seed: int = 7,
    intensity: float = 1.0,
    drop_bars: int = 0,
) -> np.ndarray:
    """Cinematic minor electro bed: sub pulse, pad chords, hats, arp."""
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    out = np.zeros(n)
    beat = 60.0 / bpm
    bar = beat * 4

    # i - VI - III - VII in A minor-ish
    prog = [[0, 3, 7], [-4, 0, 3], [3, 7, 10], [-2, 2, 5]]

    for bar_i in range(int(np.ceil(dur / bar))):
        start = bar_i * bar
        if drop_bars and bar_i < drop_bars:
            continue
        s = int(start * SR)
        e = min(n, int((start + bar) * SR))
        if e <= s:
            break
        seg_t = np.arange(e - s) / SR
        chord = prog[bar_i % len(prog)]
        pad = np.zeros(e - s)
        for note in chord:
            for octv in (0, 1):
                f = midi_to_hz(key + note + 12 * octv)
                for det in (-0.7, 0.0, 0.7):
                    pad += 0.035 * np.sin(2 * np.pi * (f + det) * seg_t + rng.uniform(0, 6.28))
        pad = lowpass(pad, 2600)
        envp = np.minimum(1, seg_t / 0.5) * np.minimum(1, np.maximum(0, (bar - seg_t)) / 0.7)
        out[s:e] += pad * envp * 0.9

    # sub + kick pulse
    for k in range(int(dur / beat)):
        s = int(k * beat * SR)
        e = min(n, s + int(beat * 0.85 * SR))
        if e <= s:
            break
        st = np.arange(e - s) / SR
        f = midi_to_hz(key - 12 + (-2 if k % 4 == 0 else 0))
        out[s:e] += 0.44 * np.sin(2 * np.pi * f * st) * np.exp(-st * 3.4)
        out[s:e] += 0.18 * np.sin(2 * np.pi * 62 * st) * np.exp(-st * 26)

    # hats on 8ths
    for k in range(int(dur / (beat / 2))):
        s = int(k * (beat / 2) * SR)
        e = min(n, s + int(0.06 * SR))
        if e <= s:
            break
        st = np.arange(e - s) / SR
        out[s:e] += 0.05 * bandpass(rng.standard_normal(e - s), 6000, 15000).__abs__() * np.exp(-st * 70)

    # plucky arp on 16ths, entering after 4 bars
    arp_notes = [0, 7, 12, 3, 10, 12, 15, 19]
    for k in range(int(dur / (beat / 4))):
        start = k * beat / 4
        if start < bar * 2:
            continue
        s = int(start * SR)
        e = min(n, s + int(0.22 * SR))
        if e <= s:
            break
        st = np.arange(e - s) / SR
        f = midi_to_hz(key + 12 + arp_notes[k % len(arp_notes)])
        tone = np.sin(2 * np.pi * f * st) + 0.35 * np.sin(4 * np.pi * f * st)
        out[s:e] += 0.07 * tone * np.exp(-st * 22)

    # gentle pumping
    t = np.arange(n) / SR
    out *= 1 - 0.22 * (0.5 + 0.5 * np.cos(2 * np.pi * t / beat))
    out = lowpass(out, 14000)
    return fade(out * intensity, 1.0, 1.2)


# ---------------------------------------------------------------------------
# io
# ---------------------------------------------------------------------------
def write_wav(path: Path, x: np.ndarray | list, sr: int = SR) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(x, list):
        x = np.concatenate(x)
    x = np.atleast_2d(np.clip(x, -1, 1))
    if x.shape[0] == 1:
        x = np.vstack([x, x])
    data = (x.T * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(data.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())
    return path


def ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


if __name__ == "__main__":
    out = ROOT / "build" / "audio"
    write_wav(out / "engine_idle.wav", idle(6.0))
    write_wav(out / "engine_start.wav", start_up())
    write_wav(out / "engine_rev.wav", rev_up())
    write_wav(out / "engine_flyby.wav", flyby())
    write_wav(out / "music_bed.wav", music_bed(30))
    write_wav(out / "sfx_whoosh.wav", whoosh())
    write_wav(out / "sfx_riser.wav", riser())
    write_wav(out / "sfx_impact.wav", impact())
    print("audio assets written to", out)
