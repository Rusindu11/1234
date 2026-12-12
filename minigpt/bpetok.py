"""A character-safe byte-pair tokeniser.

The byte tokeniser (``ByteTokenizer``) has a real failure mode on Sinhala: one
letter is three UTF-8 bytes, so the model has to get three *correlated*
decisions right in a row. A 2.8 M parameter model does not, and the output ends
up peppered with orphan continuation bytes (``�``).

This tokeniser fixes that structurally. The base vocabulary is **whole UTF-8
characters**, and merges only ever join adjacent characters, so every token is a
valid string and ``decode`` can never produce a broken byte sequence — no
``errors="replace"`` anywhere.

    tok = BPETokenizer.train(text, vocab_size=4096)
    ids = tok.encode("ශ්‍රී ලංකාව")
    tok.decode(ids) == "ශ්‍රී ලංකාව"          # true for *any* id sequence

Implementation notes
--------------------
* Merges are learned on a slice of the corpus (``train_chars``, 4 M by default)
  using a heap over pair frequencies with lazy invalidation, then applied with a
  rank-priority heap. The naive "rescan the whole sequence per merge" version
  was O(vocab · corpus) and never finished on 55 M characters.
* ``encode`` runs the merges with a priority queue: at every step the adjacent
  pair with the lowest merge rank is joined. That is the same greedy rule
  GPT-2 uses, done in O(n log n) instead of O(n · merges).
* Unknown characters (outside the 500 most frequent) map to ``<unk>``: output
  stays valid UTF-8, it just loses information.
"""

from __future__ import annotations

import heapq
import json
from collections import Counter

__all__ = ["BPETokenizer"]

UNK = "<unk>"


class BPETokenizer:
    name = "bpe"

    def __init__(self, chars: list[str], merges: list[tuple[int, int]]) -> None:
        self.chars = list(chars)
        self.merges = [tuple(m) for m in merges]
        if UNK not in self.chars:
            raise ValueError(f"base vocabulary is missing {UNK!r}")
        self.stoi = {c: i for i, c in enumerate(self.chars)}
        self.unk_id = self.stoi[UNK]
        self.itos: dict[int, str] = {i: c for i, c in enumerate(self.chars)}
        for rank, (a, b) in enumerate(self.merges):
            self.itos[len(self.chars) + rank] = self.itos[a] + self.itos[b]
        self.ranks = {pair: rank for rank, pair in enumerate(self.merges)}

    # ------------------------------------------------------------- training
    @staticmethod
    def _pair_counts(seq: list[int]) -> Counter:
        return Counter(zip(seq, seq[1:]))

    @classmethod
    def train(cls, text: str, vocab_size: int = 4096, max_chars: int = 500,
              train_chars: int = 4_000_000, min_freq: int = 2) -> "BPETokenizer":
        """Learn up to ``vocab_size`` tokens from ``text``.

        Only the first ``train_chars`` characters are used for *learning* the
        merges; the learned vocabulary is then applied to the whole corpus by
        ``encode``. On a 55 M character corpus this is the difference between
        minutes and hours, and the merge statistics are stable well before 4 M.
        """
        sample = text[:train_chars]
        counts = Counter(sample)
        keep = [c for c, _ in counts.most_common(max_chars - 1) if c != UNK]
        chars = [UNK] + keep
        stoi = {c: i for i, c in enumerate(chars)}

        seq = [stoi.get(ch, 0) for ch in sample]
        vocab: dict[int, str] = {i: c for i, c in enumerate(chars)}
        merges: list[tuple[int, int]] = []
        pair_freq = cls._pair_counts(seq)

        # index of every occurrence of every pair: pair -> set of positions
        positions: dict[tuple[int, int], set[int]] = {}
        for pos, pair in enumerate(zip(seq, seq[1:])):
            positions.setdefault(pair, set()).add(pos)

        heap = [(-freq, pair) for pair, freq in pair_freq.items() if freq >= min_freq]
        heapq.heapify(heap)

        while heap and len(vocab) < vocab_size:
            neg_freq, pair = heapq.heappop(heap)
            freq = -neg_freq
            live = positions.get(pair)
            current = len(live) if live else 0
            if current < min_freq:
                continue
            if current != freq:                      # stale entry
                heapq.heappush(heap, (-current, pair))
                continue

            a, b = pair
            new_id = len(vocab)
            vocab[new_id] = vocab[a] + vocab[b]
            merges.append(pair)

            touched: Counter = Counter()
            for pos in sorted(live):
                # positions shift down as earlier neighbours are merged, so
                # skip anything that no longer starts with this pair
                if pos + 1 >= len(seq) or seq[pos] != a or seq[pos + 1] != b:
                    continue
                if pos > 0:
                    before = (seq[pos - 1], a)
                    positions.get(before, set()).discard(pos - 1)
                    touched[before] -= 1
                touched[(a, b)] -= 1
                if pos + 2 < len(seq):
                    after = (b, seq[pos + 2])
                    positions.get(after, set()).discard(pos + 1)
                    touched[after] -= 1
                seq[pos] = new_id
                del seq[pos + 1]
                if pos > 0:
                    new_before = (seq[pos - 1], new_id)
                    positions.setdefault(new_before, set()).add(pos - 1)
                    touched[new_before] += 1
                if pos + 1 < len(seq):
                    new_after = (new_id, seq[pos + 1])
                    positions.setdefault(new_after, set()).add(pos)
                    touched[new_after] += 1

            for other, delta in touched.items():
                if delta and other != pair:
                    total = len(positions.get(other, ()))
                    if total:
                        heapq.heappush(heap, (-total, other))
            positions.pop(pair, None)

        return cls(chars, merges)

    # ------------------------------------------------------------- encoding
    @property
    def vocab_size(self) -> int:
        return len(self.itos)

    def encode(self, text: str) -> list[int]:
        """Greedy BPE using a rank-priority heap over adjacent pairs."""
        ids = [self.stoi.get(ch, self.unk_id) for ch in text]
        n = len(ids)
        if n < 2 or not self.ranks:
            return ids

        prev = list(range(-1, n - 1))     # prev[i] = index of the symbol before i
        nxt = list(range(1, n + 1))       # nxt[i]  = index of the symbol after i
        nxt[n - 1] = -1
        alive = [True] * n
        version = [0] * n                 # bumped whenever a slot changes
        heap: list[tuple[int, int, int, int]] = []

        def push(i: int) -> None:
            j = nxt[i]
            if i < 0 or j < 0:
                return
            rank = self.ranks.get((ids[i], ids[j]))
            if rank is not None:
                heapq.heappush(heap, (rank, version[i], i, len(self.chars) + rank))

        for i in range(n - 1):
            push(i)

        base = len(self.chars)
        while heap:
            rank, ver, i, new_id = heapq.heappop(heap)
            j = nxt[i]
            if not alive[i] or j < 0 or not alive[j] or version[i] != ver:
                continue
            if self.ranks.get((ids[i], ids[j])) != rank:
                continue
            ids[i] = new_id
            alive[j] = False
            nxt[i] = nxt[j]
            if nxt[j] >= 0:
                prev[nxt[j]] = i
            version[i] += 1
            version[j] += 1
            push(prev[i] if prev[i] >= 0 else i)
            push(i)

        return [ids[i] for i in range(n) if alive[i]]

    def decode(self, ids) -> str:
        return "".join(self.itos.get(int(i), UNK) for i in ids)

    decode_clean = decode

    # ------------------------------------------------------------------ io
    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"type": "bpe", "chars": self.chars,
                       "merges": [list(m) for m in self.merges]}, fh)

    @classmethod
    def load(cls, path: str) -> "BPETokenizer":
        with open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
        return cls(meta["chars"], [tuple(m) for m in meta["merges"]])
