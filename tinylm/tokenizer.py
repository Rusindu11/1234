"""
Character-level tokenizer, written from scratch.

No subword library, no tokenizer dependency: the vocabulary is simply the set of
characters that appear in the corpus. Sinhala is an abugida, so characters carry
a lot of information (consonant + inherent vowel + combining marks), which makes
char-level modelling work surprisingly well on small data.
"""

import json


class CharTokenizer:
    def __init__(self, vocab):
        self.vocab = list(vocab)
        self.stoi = {c: i for i, c in enumerate(self.vocab)}
        self.itos = {i: c for i, c in enumerate(self.vocab)}

    @classmethod
    def from_file(cls, path):
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
        return cls(meta["vocab"])

    def __len__(self):
        return len(self.vocab)

    def encode(self, text):
        """Unknown characters are dropped (the model has no <unk> token)."""
        return [self.stoi[c] for c in text if c in self.stoi]

    def decode(self, ids):
        return "".join(self.itos[int(i)] for i in ids)
