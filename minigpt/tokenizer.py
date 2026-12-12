"""Byte-level tokeniser.

A byte-level vocabulary is the simplest tokeniser that can never produce an
out-of-vocabulary token: every UTF-8 byte is a valid input, so the model can
train on English text and still generate Sinhala, emoji or code.  Vocabulary
size is 256.
"""

from __future__ import annotations

import json

import numpy as np

Array = np.ndarray


class ByteTokenizer:
    vocab_size = 256
    name = "byte"

    def encode(self, text: str) -> list[int]:
        return list(text.encode("utf-8"))

    def decode(self, ids) -> str:
        arr = np.asarray(list(ids), dtype=np.uint8)
        return bytes(arr.tobytes()).decode("utf-8", errors="replace")

    def decode_clean(self, ids) -> str:
        """Decode, dropping a trailing incomplete multi-byte sequence."""
        data = bytes(np.asarray(list(ids), dtype=np.uint8).tobytes())
        for trim in range(0, 4):
            chunk = data[: len(data) - trim] if trim else data
            try:
                return chunk.decode("utf-8")
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    # ------------------------------------------------------------------ io
    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"type": "byte", "vocab_size": 256}, fh)

    @classmethod
    def load(cls, path: str) -> "ByteTokenizer":
        return cls()


class CharTokenizer:
    """Character-level tokeniser for a fixed corpus vocabulary."""

    name = "char"

    def __init__(self, chars: list[str]) -> None:
        self.chars = list(chars)
        self.stoi = {c: i for i, c in enumerate(self.chars)}

    @property
    def vocab_size(self) -> int:
        return len(self.chars)

    @classmethod
    def from_text(cls, text: str) -> "CharTokenizer":
        return cls(sorted(set(text)))

    def encode(self, text: str) -> list[int]:
        fallback = self.stoi.get("?", 0)
        return [self.stoi.get(c, fallback) for c in text]

    def decode(self, ids) -> str:
        return "".join(self.chars[i] for i in ids if 0 <= i < len(self.chars))

    decode_clean = decode

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"type": "char", "chars": self.chars}, fh)

    @classmethod
    def load(cls, path: str) -> "CharTokenizer":
        with open(path, encoding="utf-8") as fh:
            meta = json.load(fh)
        return cls(meta["chars"])


def load_tokenizer(path: str):
    with open(path, encoding="utf-8") as fh:
        meta = json.load(fh)
    if meta["type"] == "byte":
        return ByteTokenizer()
    if meta["type"] == "bpe":
        from .bpetok import BPETokenizer

        return BPETokenizer.load(path)
    return CharTokenizer(meta["chars"])


__all__ = ["ByteTokenizer", "CharTokenizer", "load_tokenizer"]
