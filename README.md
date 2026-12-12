# miniGPT — මුල සිටම හදපු AI model එකක් (+ website)

One GPT-2 style language model written **from scratch in NumPy** — autograd
engine, transformer, tokeniser, AdamW optimiser and training loop — plus a Flask
website that serves it and shows the training curves.

**The model is a merge of everything this project trained on.** Both earlier
single-domain runs (Shakespeare, GitHub code) were folded into one corpus, then
trading material, then Sinhala text, assistant dialogue and dataset tables:

| domain | what it is | bytes |
| --- | --- | --- |
| Shakespeare | Tiny Shakespeare (public domain) | 1.1 MB |
| GitHub code | 84 top-starred repositories, 6 languages | 14.8 MB |
| Trading | your documents, licensed trading repos, market-data tables | 2.9 MB |
| Sinhala text | Sinhala Wikipedia/news, Tipitaka, Q&A pairs, fact-checks | 58.8 MB (87 docs) |
| Assistant | LAION Open-Assistant repository + dialogue turns | 4.2 MB (785 docs) |
| Dataset tables | 156 Kaggle-style CSVs + a generated SQLite dump | 6.4 MB (158 docs) |
| **merged corpus** | `data/combined/corpus.txt` | **88.2 MB** (1,676 documents) |

| model | trained on | params | val loss |
| --- | --- | --- | --- |
| **Unified v3** | 88 MB merged corpus, character-safe BPE-4096 | 3.49 M | **4.233** (ppl 68.9) at 1,600 steps |
| Unified v2 | same corpus, byte tokens | 2.76 M | 2.338 (ppl 10.4) at 4,200 steps* |
| Unified v1 | 18.8 MB (code + plays + trading only) | 2.76 M | 1.317 (ppl 3.7) |

Losses are not directly comparable across tokenisers: v2 uses byte tokens while
v3 uses 4096 character-safe BPE tokens. v2's low Sinhala validation loss masked
a serious generation failure (0 % valid UTF-8 in Sinhala samples). v3's BPE
decoder guarantees valid UTF-8; the tested Sinhala samples were all valid and
entirely Sinhala script. The site serves v3; v1 and v2 checkpoints are retained
for comparison (`checkpoints/gpt_unified.npz` and `gpt_unified_v2.npz`).

The single-domain checkpoints (`checkpoints/gpt_nano.npz`, `gpt_github.npz`) are
still in the repo for comparison, but the site serves the unified model only.

No PyTorch. No JAX. No TensorFlow. Bundled local text inference needs no model API key; optional Ollama local-model and GitHub Models text adapters are configured server-side. Everything is ~2,300 lines
of readable Python (plus a small Flask front-end) that you can follow from
`Tensor.backward()` to `model.generate()`.

සිංහලෙන් කෙටියෙන්: tokenizer එකේ ඉඳන් attention, backpropagation, optimizer සහ
website එක දක්වා ඔක්කොම මේ repo එකේ පේළියෙන් පේළිය ලියලා තියෙනවා. කිසිම
deep-learning library එකක් පාවිච්චි කරලා නැහැ.

---

## Live preview

```
make setup      # .venv + numpy + flask
make data       # download Tiny Shakespeare, byte-tokenise it
make train      # ~1 hour on 2 CPU cores (or: make train-fast)
make serve      # http://localhost:5000
```

The site has three pages:

| Page | What it does |
| --- | --- |
| `/` | ChatGPT-inspired chat shell, local conversation history, prompt starters, controls, and a selector for installed text checkpoints |
| `/training` | Dashboard — loss curve, LR schedule, model config, exact commands to retrain |
| `/integrations` | Capability status and the user-provided image/video/research/agent project references |

The Research menu supports unauthenticated **public GitHub repository search** (rate-limited; it does not search code or the wider web). Text chat can optionally use **Ollama** on a host reachable from the Flask server (local model weights; see `docs/ai-integrations-roadmap.md`) or **GitHub Models AI** with server-side credentials and account-dependent access/quota.

The Flask app serves unified v3 by default and can switch among installed text checkpoints. Conversation history is browser-local. The chat shell is installable as a PWA; its offline cache is only for the app shell, while generation still needs the server. Image/video generation is intentionally disabled in this text-only setup; GitHub’s free API does not provide media inference. Deep web research remains unavailable, and the small local text-completion model is not a dependable assistant.

---

## What is inside

```
minigpt/
  tensor.py      autograd engine: Tensor + 20 ops, fused softmax / cross-entropy /
                 layer-norm / GELU kernels, no-grad mode, dtype tracking
  nn.py          Module system, Linear, Embedding, LayerNorm, Dropout,
                 AdamW with decoupled weight decay + cosine LR schedule
  model.py       GPT-2 style decoder: causal multi-head attention,
                 pre-LN blocks, GELU MLP, tied embeddings, sampler
  tokenizer.py   byte/character tokenisers; bpetok.py adds character-safe BPE
  data.py        memory-mapped token datasets with train/val splits
scripts/
  prepare_data.py  download + tokenise a corpus
  fetch_github.py  build a training corpus from top GitHub repos (+ manifest)
  fetch_trading.py build the trading corpus: your documents + licensed trading
                   repos + synthetic OHLCV/trade tables (+ manifest)
  merge_corpora.py merge Shakespeare + GitHub + trading into one corpus
  train.py         training loop (grad clip, cosine LR, eval, checkpoints, samples)
  sample.py        CLI text generation
webapp/            Flask app, templates, CSS, JS (Sinhala + English UI)
api/index.py       Vercel serverless entrypoint
tests/             numerical gradient checks + end-to-end smoke test
```

### The unified model (bundled checkpoint)

Trained from scratch on the **88 MB merged corpus** — Shakespeare, code, trading,
Sinhala text, assistant dialogue and dataset tables shuffled together. This is
the checkpoint the website serves.

| metric | value |
| --- | --- |
| Architecture | 6 layers / 6 heads / 192 wide, block 192 (the `mini` preset) |
| Parameters | 3.49 M (tied embeddings) |
| Steps | 1,600 × batch 16 × 192 tokens ≈ 4.9 M tokens |
| Corpus | 88.2 MB / 1,676 docs → 29.05 M train / 793,572 val BPE tokens |
| Tokeniser | 4,096 tokens: 500 base characters + 3,596 merges; whole-character base ensures valid UTF-8 |
| Validation | loss **4.2334** (perplexity 68.95); BPE loss is not comparable with byte-token v2 |
| Wall-clock | 3 h 11 min total on 2 CPU cores |

| Checkpoint | `checkpoints/gpt_unified_v3.npz` |
| Training log | `checkpoints/train_history_unified_v3.json` |

A single averaged loss hides which domain is weak, so `scripts/eval_domains.py`
scores every domain separately on the held-out split:

```
python scripts/eval_domains.py --checkpoint checkpoints/gpt_unified_v3.npz --blocks 12
  github        12 windows   2304 tokens loss  4.000  ppl  54.57
  sinhala       12 windows   2304 tokens loss  4.129  ppl  62.13 *
  trading       12 windows   2304 tokens loss  4.173  ppl  64.88
```

`*` means that domain is too rare in the 3 % validation tail, so part of its
windows are borrowed from the training stream and the number is optimistic.
The v3 sampling-quality probe (`scripts/sample_quality.py --samples 6`) measured
100 % valid UTF-8 for every domain; the Sinhala samples were 100 % Sinhala
characters. This tests well-formed output, not semantic fluency.

### Model 1 — GitHub code (previous run)

| metric | value |
| --- | --- |
| Steps | 2,600 (batch 16 × 128 tokens ≈ 5.3 M tokens, ~0.4 epochs) |
| Wall-clock | 79 min on 2 CPU cores |
| Final train loss | **1.212** |
| Final val loss | **1.938** (perplexity **6.9**) |
| Checkpoint | `checkpoints/gpt_github.npz` (9.8 MB) |

It learned code priors — given `import ` it ranked **c, o, j, s, r**, and
`func ` → `(`, `class ` → `=`. Exact memorisation is impossible: the architecture
is memoryless (no KV-cache / retrieval), so the only way to reproduce a training
file is to be conditioned on it directly. This checkpoint is no longer served.


```bash
python scripts/fetch_github.py          # ~15 MB from 84 repos, 50 s
python scripts/prepare_data.py --input data/github/corpus.txt --name github
python scripts/train.py --preset mini --n-embd 192 --block-size 128 \
    --batch-size 16 --max-steps 2400 --data-name github \
    --out checkpoints/gpt_github.npz
```

The collector asks the GitHub API for the most-starred repos per language,
keeps only permissively licensed ones, downloads the current tree of each as a
tarball, filters for real source files, de-duplicates, shuffles and writes

```
data/github/corpus.txt       the 14.7 MB corpus
data/github/manifest.json    per-repo provenance: stars, licence, bytes, URL
data/github/README.md        licence notes + how to rebuild
```

Every source repository is listed in the manifest and shown on the website's
home page ("Training data ආවේ කොහෙන්ද"), so the data provenance is auditable.

### Sinhala + knowledge (the fourth domain)

Built by `scripts/fetch_knowledge.py` from the sources the user supplied. Only
`github.com`, `api.github.com` and `pypi.org` are reachable from this sandbox, so
each portal is used through the route that works — recorded in
`data/knowledge/manifest.json`:

| requested | what actually landed in the corpus | licence |
| --- | --- | --- |
| `si.wikipedia.org` | 33 MB Sinhala news + Sinhala Wikipedia articles, 26 MB Sinhala Tipitaka, 0.4 MB Q&A pairs, 6.3 MB fact-checked news, 4.6 MB lyrics | scraped public text / public-domain canon |
| `github.com/LAION-AI/Open-Assistant` | the repo itself: 786 files of code, docs and safety directories + extracted `user:`/`assistant:` dialogue turns | Apache-2.0 |
| `kaggle.com` | 159 Kaggle-shaped CSV tables (weather, cities, complaints, stocks, …) from the `plotly/datasets` mirror | MIT |
| `datasetsearch.research.google.com` | the open-dataset catalogue (`awesome-public-datasets`, ODC-BY-1.0) | ODC-BY-1.0 |
| `aifordatabase.com` | no machine-readable dataset is published there, so the *format* is generated: `ai_datasets.sqlite` (market days, positions, model runs, dataset registry) + its schema and query log as text | own work |

```bash
python scripts/fetch_knowledge.py                    # ~66 MB, ~3 min
python scripts/merge_corpora.py                      # 5 domains -> 88 MB corpus
python scripts/prepare_data.py --input data/combined/corpus.txt --name combined --val-fraction 0.03
python scripts/train.py --preset mini --n-embd 192 --block-size 192 --batch-size 16 \
    --max-steps 2200 --data-name combined --out checkpoints/gpt_unified_v2.npz
```

### Trading data (the third domain)

The trading corpus is built by `scripts/fetch_trading.py` and merged in by
`scripts/merge_corpora.py`:

| source | what it contributes |
| --- | --- |
| `data/trading/sources/cse_audit_report.txt` | your Colombo Stock Exchange report, 2019–2026 (ASPI closes, turnover, market cap, sector moves, analysis notes) |
| `data/trading/sources/binance_bot_guide.txt` | your Binance bot build guide (spot/futures, risk controls, deployment) |
| `data/trading/sources/neuraltrader_docs.txt` | `neuraltrader_ai` architecture, safety and deployment docs |
| `data/trading/sources/trader_ui_signals.txt` | the BUY/SELL/HOLD signal text, indicator readings and risk rationale from your trading UI |
| 10 GitHub repositories | permissively licensed trading code — `zipline`, `FinRL`, `qlib`, `TradingAgents`, `Vibe-Trading`, `QuantDinger`, `daily_stock_analysis`, … (see `data/trading/manifest.json`) |
| synthetic tables | 30 OHLCV tables (5 pairs × 6 timeframes, with RSI/EMA/ATR columns), 120 closed trades in CSV + JSONL, and a risk-event log |

**Honest labelling:** the OHLCV and trade tables are generated with a seeded
random walk. They teach the model the *shape* of a candle table and a trade log
(`timestamp,open,high,low,close,volume,…`), not real prices — there is no live
exchange feed in this environment. Every number that came from your own
documents is verbatim in `data/trading/sources/`.

```bash
python scripts/fetch_trading.py                          # documents + synthetic tables
python scripts/fetch_trading.py --repos --target-mb 2.5  # + licensed trading repos
python scripts/merge_corpora.py                          # -> data/combined/corpus.txt
python scripts/prepare_data.py --input data/combined/corpus.txt --name combined --val-fraction 0.05
python scripts/train.py --preset mini --n-embd 192 --block-size 192 --batch-size 16 \
    --max-steps 2800 --data-name combined --out checkpoints/gpt_unified.npz
```

### Model 2 — Shakespeare (previous run)

This was the original demo run; it is no longer served by the website.

| metric | value |
| --- | --- |
| Steps | 3,000 (≈ 9.2 M tokens, ~3 epochs) |
| Wall-clock | 54 min on 2 CPU cores |
| Final train loss | **1.24** |
| Final val loss | **1.864** (perplexity **6.45**) |
| Checkpoint | `checkpoints/gpt_nano.npz` (3.1 MB) |

```
$ python scripts/sample.py --prompt "ROMEO:" --tokens 120 --temperature 0.75
ROMEO:
What, then can your comes upon a pardon to the king
That you shall well of your tongue had live.

BUCKINGHAM:
Well, conceive me love you, when I am well:
```

Word-shaped, speaker-tag-shaped, Elizabethan-ish — and still nonsense with a
0.84 M parameter model. That is exactly what a "from scratch" model looks like
at this budget.

### Architecture (nano preset)

| | |
| --- | --- |
| Layers / heads / width | 4 / 4 / 128 |
| Context window | 128 tokens |
| Vocabulary | 256 (UTF-8 bytes) |
| Parameters | **0.84 M** (tied embeddings) |
| Training | 3,000 steps × 24 × 128 tokens ≈ 9.2 M tokens (~3 epochs) |
| Hardware | CPU only, 2 cores |
| Result | val loss 1.864 · perplexity 6.45 |

---

## The parts worth reading

**1. Autograd (`minigpt/tensor.py`)**

Forward ops build a graph of closures; `backward()` topologically sorts the graph
and walks it once, accumulating each node's gradient *before* calling its
closure (this is what makes diamond-shaped sub-graphs safe — sharing `embedding`
between the input lookup and the output projection is exactly that case).
The graph is freed as the walk proceeds to break reference cycles.

```python
x = Tensor([[1.0, 2.0], [3.0, 4.0]], requires_grad=True)
loss = (x * x).sum()
loss.backward()
print(x.grad)          # [[2. 4.] [6. 8.]]
```

**2. Two independent verifications**

`tests/test_attention_ref.py` re-implements the whole transformer in plain
NumPy — per-head, explicit causal loop — and asserts the same weights produce
the same logits:

```
PASS  forward matches reference (max|Δ|=6.40e-08, rel=2.44e-07)
PASS  past logits unchanged by future edits
```

`tests/test_minigpt.py` checks gradients:**

Every primitive, every fused kernel and a whole transformer block are checked
against central finite differences in float64:

```
PASS  wpe.weight(2, 6)     analytic=-0.050870 numeric=-0.050870
PASS  h0.attn.c_proj.bias(6,) analytic=-0.142565 numeric=-0.142565
PASS  loss more than halved   (5.551 -> 0.305)
✅ all checks passed
```

**3. Causality**

`CausalSelfAttention` masks the upper triangle of the attention scores with
`-1e9` before the softmax, so position *t* can only attend to ≤ *t*.

**4. Sampling**

Temperature, top-k, nucleus (top-p) sampling plus a repetition penalty and
n-gram blocking, all in `GPT.generate` with a seeded NumPy generator.

Why two extra knobs: a memoryless softmax over the next byte will happily lock
onto one token — `"def softmax(x):\n"` → a run of spaces that never ends. The
repetition penalty and `no_repeat_ngram` break those loops; every model in the
website ships its own sampling defaults (`REGISTRY[...]["sampling"]`).

**5. Bugs this project found in itself**

* `train.py` used to build the AdamW optimiser from a freshly initialised
  `GPT(cfg)` *before* loading the checkpoint, so the optimiser held orphaned
  random tensors and resumed training silently froze the model (two checkpoints
  200 steps apart were bit-identical). Fixed, with `tests/test_resume.py`
  asserting the exact failure mode.
* Reshape/attention gradient paths are covered by both a reference
  implementation (`tests/test_attention_ref.py`) and finite differences.

---

## Train on your own text

```bash
# any UTF-8 file works — English, Sinhala, code, song lyrics...
python scripts/prepare_data.py --input my_text.txt --name mine
python scripts/train.py --data-name mine --out checkpoints/gpt_mine.npz --max-steps 2000
```

Because the tokeniser is byte-level, Sinhala text trains without any vocabulary
work — the model simply spends more tokens per character.

### Presets

| preset | layers | heads | width | block | notes |
| --- | --- | --- | --- | --- | --- |
| `nano` | 4 | 4 | 128 | 128 | ~1 h on 2 CPU cores, the demo checkpoint |
| `mini` | 6 | 6 | 192 | 192 | ~3 h, noticeably better English |
| `small` | 6 | 6 | 384 | 256 | needs a GPU-sized budget; NumPy will crawl |

Speed on this machine: **~2.9 k tokens/s** training (~1.08 s/step at batch 24 × 128),
~11 ms per generated token.

---

## Deploy to Vercel

`vercel.json` + `api/index.py` are included. The function loads the checkpoint
from `checkpoints/` at cold start (npz files over ~4 MB must be committed or
pulled from object storage, as Vercel functions have a 250 MB bundle limit).

```bash
vercel deploy
```

---

## Honest limitations

* **2.76 M parameters trained on 18.8 MB** — a teaching model. It writes
  code-shaped, play-shaped and table-shaped text; it cannot answer questions,
  do maths, or speak Sinhala fluently (Sinhala is *possible* with the byte
  tokeniser, just far outside its budget).
* **The trading market tables are synthetic.** No live exchange feed is
  reachable from this environment, so OHLCV rows are a seeded random walk. The
  model learned the *column shape*, not real prices; do not read a generated
  candle as a forecast.
* The 84 GitHub repositories + 10 trading repositories are permissively
  licensed (MIT / Apache-2.0 / BSD / ISC / MPL-2.0 / Unlicense); see
  `data/github/manifest.json` and `data/trading/manifest.json`.
* No KV-cache: each generated token re-runs the whole prefix.
  With a 128-token context that costs ~16 ms/token on this CPU.
* Training is float32 and single-threaded outside BLAS; no mixed precision.

If you want a bigger model, the code does not change — only `GPTConfig` does.

## License

MIT (see `LICENSE`). Tiny Shakespeare corpus: public domain.
