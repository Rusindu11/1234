# Honda CB600F Hornet — Sinhala Review Video

A ready-to-upload YouTube review of the **Honda CB600F Hornet (PC41)**, narrated in
Sinhala, built end-to-end in this repository: script → voice-over → visuals →
soundtrack → captions.

## Deliverables

| File | What it is |
|---|---|
| `Honda-CB600F-Hornet-Review-Sinhala.mp4` | The finished video — 1920×1080, 30 fps, H.264 + AAC, ~4:18 |
| `Honda-CB600F-Hornet-Review-Sinhala.srt` | Sinhala captions (72 cues) |
| `Honda-CB600F-Hornet-Review-English.srt` | English translation captions (47 cues) |
| `CHAPTERS.md` / `chapters.json` | YouTube chapter markers |
| `poster.jpg` | 1920×1080 still grabbed from the render (custom-thumbnail helper) |
| `assets/img/thumbnail-ref.jpg` | The supplied thumbnail, also used as an on-screen insert |

## Structure

| # | Time | Chapter | On screen |
|---|---|---|---|
| 1 | 0:00 | Cold open | 600cc BEAST title, speed lines |
| 2 | 0:03 | හැඳින්වීම · Intro | Hero bike, thumbnail inset |
| 3 | 0:31 | එන්ජිම සහ ස්පෙක්ස් | Engine plate, live spec cards, rpm gauge |
| 4 | 1:25 | සවුන්ඩ් එක | Exhaust plate, start-up + idle, audio-driven waveform |
| 5 | 1:41 | 11,000 rpm | Redline rev, waveform |
| 6 | 1:53 | රයිඩ් එක | Cornering plate, lean-angle dial, bullet reveals |
| 7 | 2:33 | හොඳ දේවල් | Night city plate, green check list |
| 8 | 3:03 | අඩුපාඩු | Moody plate, red cross list |
| 9 | 3:33 | තීරණය | Score ring animating to **8/10** |
| 10 | 4:06 | Outro | Subscribe CTA, RIDE SAFE |

Timings are generated from the narration audio, so they shift by a few seconds if
the voice-over is re-recorded — `scripts/timeline.py` recomputes everything.

## Specs quoted in the video (2007–2010 PC41)

599 cc liquid-cooled DOHC inline-four (CBR600RR derived) · 102 hp / 75 kW @ 12,000 rpm ·
63.5 Nm @ 10,500 rpm · 6-speed, chain · 173 kg dry / 198 kg wet · 800 mm seat ·
19 L tank · 296 mm twin front discs, 41 mm USD fork · aluminium mono-backbone frame ·
0–100 km/h ≈ 3.5 s · top speed ≈ 230 km/h.

Sources: motorbikecatalog 2007 CB600F data sheet, bikez 2007 CB600F page,
NastyNils PC41 buyer's guide.

## How it is built

```
sinhala-video/
├── audio/vo/0*.mp3          narration stems (Sinhala, one per chapter)
├── assets/fonts             Noto Sans Sinhala, Anton, Inter (TTF)
├── assets/img               generated photo plates + supplied thumbnail
├── scripts/
│   ├── textengine.py        HarfBuzz shaping + FreeType raster for Sinhala type
│   ├── timeline.py          scene list, durations measured from the VO
│   ├── audio_design.py      procedural inline-four engine, SFX and music bed
│   ├── render_engine.py     frame compositor (Ken Burns, kinetic type, data motion)
│   ├── assembly.py          ffmpeg encode + soundtrack mix + mux
│   ├── build_all.py         2-process parallel render driver
│   ├── script_text.py       narration script + English translation
│   └── subtitles.py         SRT generation
└── build/                   intermediates (video parts, mix, logs, timelines)
```

After re-rendering with changed on-screen copy, refresh the captions and chapter file:

```bash
cd sinhala-video/scripts && python3 subtitles.py && python3 assembly.py mux   # mux also rewrites chapters
```

Rebuild everything:

```bash
cd sinhala-video/scripts
pip install --break-system-packages pillow numpy uharfbuzz freetype-py imageio-ffmpeg
python3 build_all.py          # ~12 min on 2 cores
python3 subtitles.py          # regenerate captions after any script edit
```

Notes on the pipeline:

* **Sinhala type.** Pillow here has no libraqm, so `ImageDraw.text()` breaks Sinhala
  conjuncts and vowel signs. `textengine.py` shapes with HarfBuzz, rasterises glyphs
  with FreeType, and falls back per-character to Inter for Latin/digits — so
  "599cc" and "Honda" render in the right face inside Sinhala sentences.
* **Engine sound.** No sample libraries exist in the sandbox, so the inline-four is
  synthesised: four detuned harmonic stacks firing at 2× rpm, a half-order thump,
  and an rpm-tracking resonant exhaust. The music bed is a procedural 90 BPM
  minor progression sidechain-ducked under the narration.
* **Captions.** Sentence timings are interpolated inside each narration clip by
  character count, which tracks Sinhala speech rate well.

## Licence / credits

Photo plates are AI-generated; the thumbnail was supplied by the channel owner.
Fonts are OFL (Noto Sans Sinhala, Anton, Inter). Spec figures belong to their
respective publishers.
