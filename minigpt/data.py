"""Batch loading helpers for pre-tokenised corpora (``.npy`` int32 files)."""

from __future__ import annotations

import numpy as np

Array = np.ndarray


class TokenDataset:
    def __init__(self, path: str, block_size: int, dtype=np.uint16) -> None:
        self.data = np.fromfile(path, dtype=dtype).astype(np.int64)
        self.block_size = block_size
        if len(self.data) < block_size + 2:
            raise ValueError(
                f"corpus too small ({len(self.data)} tokens) for block size {block_size}"
            )

    def __len__(self) -> int:
        return len(self.data) - self.block_size - 1

    def get_batch(self, batch_size: int, split: str = "train",
                  rng: np.random.Generator | None = None):
        rng = rng or np.random.default_rng()
        n = len(self)
        if split == "train":
            limit = int(n * 0.9)
            offsets = rng.integers(0, limit, size=batch_size)
        else:
            limit = int(n * 0.9)
            offsets = rng.integers(limit, n, size=batch_size)
        x = np.stack([self.data[i: i + self.block_size] for i in offsets])
        y = np.stack([self.data[i + 1: i + 1 + self.block_size] for i in offsets])
        return x, y


def write_tokens(ids, path: str) -> None:
    arr = np.asarray(ids)
    dtype = np.uint16 if arr.max(initial=0) < 65536 else np.uint32
    arr.astype(dtype).tofile(path)


__all__ = ["TokenDataset", "write_tokens"]
