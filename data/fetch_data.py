#!/usr/bin/env python3
"""
Fetch the corpora used to train TinyLM (Sinhala + English).

We deliberately do NOT commit raw text to the repo (licensing + size).
Instead this script clones the public source repos and extracts plain text.

Sources
-------
Sinhala news prose   : LIRNEasia/MisinformationCorpusSinhala  (CC BY 4.0)
Sinhala song lyrics  : binodmx/sinhala-songs-corpus           (MIT)
English prose        : karpathy/char-rnn  (Tiny Shakespeare, public domain)

Usage:
    python data/fetch_data.py            # clones into data/raw/, writes data/text/*.txt
"""

import csv
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
OUT = os.path.join(ROOT, "data", "text")

REPOS = {
    "news": ("https://github.com/LIRNEasia/MisinformationCorpusSinhala.git", 19),
    "songs": ("https://github.com/binodmx/sinhala-songs-corpus.git", 6),
    "charrnn": ("https://github.com/karpathy/char-rnn.git", 40),
}


def log(msg):
    print(f"[fetch] {msg}", flush=True)


def clone(name, url):
    dest = os.path.join(RAW, name)
    if os.path.isdir(os.path.join(dest, ".git")):
        log(f"{name}: already present, skipping clone")
        return dest
    os.makedirs(RAW, exist_ok=True)
    log(f"{name}: cloning {url}")
    subprocess.run(
        ["git", "clone", "--depth", "1", "-q", url, dest],
        check=True,
    )
    return dest


def clean(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = text.replace("\t", " ")
    # collapse runs of blank lines
    lines = [ln.rstrip() for ln in text.split("\n")]
    out, blank = [], 0
    for ln in lines:
        if ln:
            blank = 0
            out.append(ln)
        else:
            blank += 1
            if blank <= 1:
                out.append("")
    return "\n".join(out).strip()


def sinhala_news(raw_dir):
    """3k Sinhala news articles.

    NOTE: the repo's Corpus.csv has lost its Sinhala characters (they are all
    literal "?"), but Corpus.xlsx still carries the original text, so we read
    the spreadsheet directly (xlsx is just a zip of XML files).
    """
    import re as _re
    import zipfile
    from xml.etree import ElementTree as ET

    NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    path = os.path.join(raw_dir, "Corpus.xlsx")
    with zipfile.ZipFile(path) as z:
        shared = ET.fromstring(z.read("xl/sharedStrings.xml"))
        strings = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in shared]
        sheets = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))
        sheet = ET.fromstring(z.read(sheets[0]))

    rows = []
    for row in sheet.iter(NS + "row"):
        cells = {}
        for c in row.iter(NS + "c"):
            ref = c.get("r") or ""
            m = _re.match(r"([A-Z]+)", ref)
            if not m:
                continue
            v = c.find(NS + "v")
            if c.get("t") == "s" and v is not None:
                cells[m.group(1)] = strings[int(v.text)]
            elif v is not None:
                cells[m.group(1)] = v.text
        rows.append(cells)
    if not rows:
        return []

    header = {name.strip().lower(): col for col, name in rows[0].items()}
    col = header.get("content")
    if col is None:
        raise SystemExit("could not find 'content' column in Corpus.xlsx")

    docs = []
    for r in rows[1:]:
        txt = clean(r.get(col) or "")
        if len(txt) > 200:
            docs.append(txt)
    return docs


def sinhala_lyrics(raw_dir):
    path = os.path.join(raw_dir, "sinhala_songs_corpus.json")
    with open(path, encoding="utf-8") as f:
        songs = json.loads(f.read(), strict=False)  # corpus has raw control chars
    docs = []
    for song in songs:
        txt = clean(song.get("lyrics") or "")
        if len(txt) > 100:
            docs.append(txt)
    return docs


def english_shakespeare(raw_dir):
    path = os.path.join(raw_dir, "data", "tinyshakespeare", "input.txt")
    text = clean(open(path, encoding="utf-8").read())
    # split into scene-ish paragraphs so it interleaves nicely with Sinhala
    return [p.strip() for p in text.split("\n\n") if len(p.strip()) > 200]


def write_docs(path, docs):
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n\n".join(docs))
    n_chars = sum(len(d) for d in docs)
    log(f"wrote {os.path.relpath(path, ROOT)}: {len(docs)} docs, {n_chars:,} chars")


def main():
    os.makedirs(OUT, exist_ok=True)

    news_dir = clone("news", REPOS["news"][0])
    songs_dir = clone("songs", REPOS["songs"][0])
    char_dir = clone("charrnn", REPOS["charrnn"][0])

    write_docs(os.path.join(OUT, "si_news.txt"), sinhala_news(news_dir))
    write_docs(os.path.join(OUT, "si_lyrics.txt"), sinhala_lyrics(songs_dir))
    write_docs(os.path.join(OUT, "en_shakespeare.txt"), english_shakespeare(char_dir))

    log("done. next: python data/prepare.py")


if __name__ == "__main__":
    sys.exit(main())
