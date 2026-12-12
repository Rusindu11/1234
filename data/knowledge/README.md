# Knowledge corpus — Sinhala text, Open-Assistant, dataset tables

This directory holds the fifth training domain, built from the five sources the
user asked for. Only `github.com`, `api.github.com` and `pypi.org` are reachable
from this sandbox, so every source is used through the route that actually works
here — and the manifest says exactly which route that was.

```
data/knowledge/
  corpus.txt            66 MB: Sinhala prose + assistant dialogue + tables
  manifest.json         per-source bytes, licence and route
  ai_datasets.sqlite    tiny "database for AI" built in this repo
```

## Requested source → what was fetched

| requested | what is in the corpus | licence / note |
| --- | --- | --- |
| `si.wikipedia.org` | 33 MB of Sinhala news **and** Sinhala Wikipedia articles (`Web-Scraping-Sinhala-News-Articles`, `site: si.wikipedia.org`) | no licence file — scraped public text |
| `si.wikipedia.org` (larger prose) | 26 MB Sinhala Tipitaka, 286 chapter files (`KSDeshappriya/Sinhala-DataSet`) | public-domain religious text |
| Sinhala extras | 0.36 MB Q&A pairs (machine-translated Cornell corpus), 6.3 MB fact-checked news, 4.6 MB song lyrics | research corpora, no licence files |
| `github.com/LAION-AI/Open-Assistant` | the repository itself: 786 files of code, docs, safety directories, plus extracted user/assistant dialogue turns | **Apache-2.0** |
| `kaggle.com` | 159 Kaggle-shaped CSV tables (weather, cities, complaints, stocks, squirrel census, …) via `plotly/datasets` | **MIT** mirror — kaggle.com itself is unreachable |
| `datasetsearch.research.google.com` | the open-dataset catalogue (`awesomedata/awesome-public-datasets`, ODC-BY-1.0) + table files | catalogue entries, not the datasets themselves |
| `aifordatabase.com` | no machine-readable dataset is published there, so the *format* is generated: `ai_datasets.sqlite` with 4 tables (market days, positions, model runs, dataset registry) plus its SQL schema and query log as training text | own work |

## Rebuild

```bash
python scripts/fetch_knowledge.py                 # ~70 MB, ~3 min on this box
python scripts/fetch_knowledge.py --sinhala-mb 40 --no-tipitaka
python scripts/merge_corpora.py                   # 5 domains -> data/combined/
```

`fetch_knowledge.py` caches downloads in `data/knowledge/work/` (git-ignored);
delete that directory to force a re-download.

## Honest notes

* The Sinhala text is **real** Sinhala prose — Wikipedia articles, news, Buddhist
  canon, dialogue — so the byte-level tokeniser learns Sinhala grapheme
  sequences. At 2.8 M parameters it produces Sinhala *shaped* text, not correct
  sentences.
* `kaggle.com` and Dataset Search are not reachable from this sandbox; the
  mirrors above carry the same kind of tabular data, and `manifest.json`
  records `repo` + `license` for every one of them.
* Nothing here is user data: no Drive/Sheets/Notion content was copied into this
  domain (that lives in `data/trading/`).
