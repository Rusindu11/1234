"""Full build driver: two parallel frame workers -> concat -> soundtrack -> mux."""

from __future__ import annotations

import multiprocessing as mp
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio_design as ad
from assembly import OUT, build_audio, render_video, write_side_files
from timeline import BUILD, ROOT, build_timeline

SPLIT = 153.66  # clean scene boundary (start of "pros")


def _worker(args):
    idx, start, end = args
    render_video(BUILD / f"part{idx}.mp4", start, end)
    return idx


def main() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    scenes = build_timeline()
    total = scenes[-1].start + scenes[-1].dur
    print(f"total duration {total:.2f}s")

    jobs = [(0, 0.0, SPLIT), (1, SPLIT, total)]
    with mp.get_context("fork").Pool(2) as pool:
        pool.map(_worker, jobs)

    listing = BUILD / "parts.txt"
    listing.write_text("".join(f"file '{BUILD / f'part{i}.mp4'}'\n" for i, _, _ in jobs))
    video = BUILD / "video.mp4"
    subprocess.run([
        ad.ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(video),
    ], check=True)
    print("stitched video:", video)

    audio = BUILD / "audio.m4a"
    build_audio(audio)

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
