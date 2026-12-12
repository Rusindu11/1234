"""Regression checks for the character-safe BPE tokenizer and BPE marker scan."""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minigpt import BPETokenizer  # noqa: E402
from scripts.eval_domains import scan_windows  # noqa: E402


def main() -> None:
    sample = "සිංහල භාෂාව — code: def greet(): return 'hello'\n" * 30
    marked = "# ===== domain: sinhala | source: test\nbody follows here\n"
    tok = BPETokenizer.train(sample + marked * 4, vocab_size=128, max_chars=100,
                             train_chars=len(sample + marked * 4))
    ids = tok.encode(sample)
    assert tok.decode(ids) == sample
    assert tok.vocab_size <= 128
    # Any token sequence, including arbitrary ids, must decode as valid UTF-8.
    decoded = tok.decode([*range(tok.vocab_size), -1, tok.vocab_size + 1])
    decoded.encode("utf-8").decode("utf-8")
    assert "\ufffd" not in tok.decode([*range(len(tok.chars), tok.vocab_size)])

    with tempfile.TemporaryDirectory() as tmp:
        token_path = os.path.join(tmp, "tokenizer.json")
        tok.save(token_path)
        loaded = BPETokenizer.load(token_path)
        assert loaded.decode(loaded.encode(sample)) == sample

        # Exercise marker detection and token-offset mapping on actual BPE ids.
        token_ids = np.asarray(tok.encode(marked), dtype=np.uint16)
        stream_path = os.path.join(tmp, "tokens.bin")
        token_ids.tofile(stream_path)
        found = scan_windows(stream_path, block=2, per_domain=2,
                             tokenizer=tok)
        assert found.get("sinhala"), found
        start = found["sinhala"][0]
        assert tok.decode(token_ids[start:start + 5].tolist()).startswith("body"), (
            start, tok.decode(token_ids[start:start + 5].tolist())
        )
    print("✅ BPE tokenizer round-trip, UTF-8 invariant, and marker scan passed")


if __name__ == "__main__":
    main()
