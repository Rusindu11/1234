# TinyLM — a language model built from scratch

> **සම්පූර්ණයෙන්ම මුල සිට** — a character-level transformer language model for
> Sinhala + English, written in pure NumPy. No PyTorch, no JAX, no tokenizer
> library. The forward pass, the backpropagation, the optimiser and the sampler
> are all in this repo, and the gradients are verified against finite
> differences.

<p align="center">
  <img src="docs/loss-curve.svg" alt="training loss curve" width="620">
</p>

## What "from scratch" actually means here

| Piece | Where | Written by hand |
|---|---|---|
| Character tokenizer | `tinylm/tokenizer.py` | ✅ |
| Transformer forward pass | `tinylm/gpt.py` (`forward`) | ✅ |
| Backprop for every op | `tinylm/gpt.py` (`loss_and_grads`) | ✅ |
| AdamW + cosine LR + clipping | `tinylm/gpt.py` (`AdamW`), `tinylm/train.py` | ✅ |
| Sampling (temperature / top-k) | `tinylm/gpt.py` (`generate`) | ✅ |
| Gradient verification | `tinylm/gradcheck.py` | ✅ |
| Web demo + JSON API | `server.py`, `web/` | ✅ (stdlib only) |

The only dependency is **NumPy**.

## The model

A GPT-2 style decoder-only transformer with pre-norm blocks:

```
tokens ─► wte + wpe ─► [ LayerNorm → MultiHeadAttention → + ─► LayerNorm → MLP → + ] × 4
        ─► LayerNorm ─► wteᵀ (weight tying) ─► softmax over 187 characters
```

| | |
|---|---|
| parameters | **474,720** |
| layers / heads / width | 4 / 4 / 96 |
| context length | 96 characters |
| vocab | 187 characters (73 Sinhala) |
| attention | causal, scaled dot-product, hand-written backward |
| activation | GELU (tanh approximation) |
| norm | LayerNorm (pre-norm), hand-written backward |
| regularisation | weight decay 0.1 on matrices, global grad-norm clip 1.0 |

## The data

Everything is fetched from public GitHub repos by `data/fetch_data.py`:

| Source | Language | License |
|---|---|---|
| [LIRNEasia MisinformationCorpusSinhala](https://github.com/LIRNEasia/MisinformationCorpusSinhala) — 3,000 news articles | Sinhala prose | CC BY 4.0 |
| [binodmx/sinhala-songs-corpus](https://github.com/binodmx/sinhala-songs-corpus) — 2,270 songs | Sinhala lyrics | MIT |
| [karpathy/char-rnn](https://github.com/karpathy/char-rnn) — Tiny Shakespeare | English | public domain |

`data/prepare.py` then builds the training set:

1. paragraphs are normalised and **deduplicated** — exact hashes first, then
   6-permutation MinHash signatures to catch repeated news boilerplate and
   repeated choruses (this dropped ~2,400 duplicate paragraphs)
2. paragraphs are packed into ~1k-character blocks, deduplicated again
3. blocks are sampled to a target size and Sinhala:English ratio
4. everything is shuffled and split **randomly** 98 / 2 into train / val,
   so the validation set has the same distribution as training

Result: **2.63M characters, 74% Sinhala, 0 duplicate blocks, 187-symbol vocab**.

Two bugs worth mentioning, because they were real:

* `Corpus.csv` in the news dataset has lost its Sinhala characters (they are
  literal `?`). `Corpus.xlsx` still has them, so the fetcher parses the
  spreadsheet directly.
* A tail split of the interleaved corpus put *only English* in validation,
  which made the train/val gap look like a modelling failure. Shuffling before
  the split fixed the measurement.

## Training

```bash
make check     # finite-difference gradient check (must pass before training)
make train     # 5,600 steps, batch 12, context 96 → 6.4M characters
```

Hardware: **2 CPU cores, 3 GB RAM, no GPU.** About 0.6 s/step, ~55 minutes.

| | |
|---|---|
| steps | 5,600 |
| characters seen | 6.45M (≈ 2.5 epochs) |
| wall clock | **56 minutes** on 2 CPU cores, 0.6 s/step |
| train loss | 1.766 nats/char |
| val loss | **1.745 nats/char** (2.52 bits/char, perplexity 5.75) |
| greedy next-char accuracy | 49.4% |

Per-language validation (`python tinylm/evaluate.py`):

| split | chars scored | loss | bits/char | perplexity |
|---|---|---|---|---|
| all | 108,960 | 1.749 | 2.523 | 5.75 |
| Sinhala | 55,457 | 1.851 | 2.670 | 6.37 |
| English | 53,503 | 1.643 | 2.371 | 5.17 |

The curve at the top of this README is generated from `weights/loss.csv` by
`tools/plot_loss.py`. Training and validation track each other closely — no
overfitting, because the corpus was deduplicated first and the model is small.


## Was the backward pass right?

`tinylm/gradcheck.py` builds a tiny model (2 layers, width 8, 17-symbol vocab),
runs the analytic gradients, then estimates the same gradients with central
differences:

```
$ python tinylm/gradcheck.py
...
worst relative error: 3.784e-04
PASS - gradients match finite differences
```

All 28 parameter tensors — embeddings, both LayerNorms per block, QKV/output
projections, MLP weights and the tied output matrix — match to ~1e-4, which is
what float32 finite differences can resolve.

## Demo

```bash
python server.py     # http://localhost:8000
```

* `web/` — a small dark UI: prompt box, temperature / top-k / length sliders,
  live loss curve and training stats (fed from `weights/loss.csv`)
* `GET /api/stats` — model config, parameter count, loss curve, sources
* `POST /api/generate` — `{"prompt": "...", "max_new_tokens": 200,
  "temperature": 0.8, "top_k": 24}`

The server reloads `weights/model.npz` automatically when training writes a new
checkpoint, so you can watch the model improve while it trains.

## Sample output

```
Temperature 0.7–0.75, top-k 20–24, prompts in **bold**:

**කොළඹ**

```
කොළඹ කියන සඳහා දිවි විරෝධී විය. මේ මාධ්‍ය කොට කාලික අතුරු අවස්ථාව සහ වැඩිදුරටත්
ලබා ගනුවන් වන ප්‍රධාන ශ්‍රී සිංහලේ ජනතාව පවසන කිරීම කළමින් සිදුවී මතුරු කිරීම.
මෙම නියෝජ්‍ය හා පමණක් සිදුකළ අවසානයක් මෙරට වාර
```

**අම්මේ**

```
අම්මේ වී ඔබ නමඟේ කවෙලා නිදා සඳුවන්න ම පිපිරි මස්පදේ පා හදෙනෙකු තියෙනවා මා වැති
යාලේ වාමේ පිළිබද්දේ දෝ රන් සුදු නිදෙගා අත්සේ නිසා නිවා යට කවන කුලා නෙරෙ බැරියකා
```

**ROMEO:**

```
ROMEO: Go, that raish word on hour better of my the leade to with can I be sounders
that tea that hand A be sitt bee and that a sinst thus.
```

The last line continues into Sinhala — the model is genuinely bilingual and has
no idea which language a paragraph "should" be in. Sinhala output is
well-formed orthography (conjuncts and vowel signs land in legal positions);
meaning is where it falls apart.
```

## Honest limitations

This is a 0.5M-parameter model that saw ~6M characters on two CPU cores. It
learns **Sinhala orthography, syllable patterns, word shapes and short
collocations**. It does not know facts, cannot answer questions, and will
happily invent words — it is a base language model, not an assistant.

If you want a model that writes real Sinhala paragraphs, the next steps in
order of payoff would be:

1. **BPE tokenizer** (512–2000 merges) — 3–4× more text per token, much better
   sample quality per unit of compute
2. **more compute** — the same code on a GPU with a 20M-parameter model and
   100M tokens would be qualitatively different
3. **more Sinhala prose** — lyrics and news are narrow domains
4. **RoPE / longer context** — 96 characters is very short

## Reproduce

```bash
python3 -m pip install -r requirements.txt   # numpy only
python data/fetch_data.py                    # clone public corpora -> data/text/
python data/prepare.py                       # -> data/train.bin, data/val.bin, meta.json
python tinylm/gradcheck.py                   # verify the gradients
python tinylm/train.py --steps 5600 --n-layer 4 --n-embd 96 --n-head 4 \
    --block-size 96 --batch-size 12 --lr 3e-3
python tinylm/evaluate.py                    # per-language val loss, bits/char
python tinylm/sample.py --prompt "ශ්‍රී ලංකාව" --tokens 300
python server.py                             # demo
```

Everything runs on CPU. Raw corpora and tokenised arrays are git-ignored
(`data/raw/`, `data/*.bin`) — only the code and the trained weights
(`weights/model.npz`, 1.8 MB) are committed.

## Licence & attribution

Code: GPL-3.0 (see `LICENSE`).
Data: Sinhala news © LIRNEasia contributors (CC BY 4.0), Sinhala lyrics corpus
(MIT), Tiny Shakespeare (public domain). Attribution is kept in
`data/fetch_data.py` and `weights/meta.json`.
