"""GPT-2 style decoder-only transformer, written from scratch on ``Tensor``.

The architecture follows *Language Models are Unsupervised Multitask Learners*
(Radford et al., 2019) and nanoGPT: pre-layer-norm blocks, learned positional
embeddings, causal multi-head self-attention, GELU MLPs and weight tying
between the token embedding and the output projection.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass

import numpy as np

from .nn import Embedding, LayerNorm, Linear, Module
from .tensor import Array, Tensor, concatenate, gelu, softmax


@dataclass
class GPTConfig:
    vocab_size: int = 65
    block_size: int = 128
    n_layer: int = 4
    n_head: int = 4
    n_embd: int = 128
    dropout: float = 0.0
    bias: bool = True
    tie_embeddings: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "GPTConfig":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})

    def head_dim(self) -> int:
        assert self.n_embd % self.n_head == 0, "n_embd must be divisible by n_head"
        return self.n_embd // self.n_head


class CausalSelfAttention(Module):
    def __init__(self, cfg: GPTConfig) -> None:
        super().__init__()
        assert cfg.n_embd % cfg.n_head == 0
        self.n_head = cfg.n_head
        self.head_dim = cfg.n_embd // cfg.n_head
        self.dropout = cfg.dropout
        self.n_embd = cfg.n_embd
        self.c_attn = Linear(cfg.n_embd, 3 * cfg.n_embd, bias=cfg.bias)
        self.c_proj = Linear(cfg.n_embd, cfg.n_embd, bias=cfg.bias,
                             std=0.02 / math.sqrt(2 * cfg.n_layer))
        # Causal mask is data, recomputed lazily and cached per sequence length.
        self._mask_cache: dict[int, Array] = {}
        self.attn_cache: Array | None = None  # last attention map (for the UI)

    def _causal_mask(self, t: int) -> Array:
        mask = self._mask_cache.get(t)
        if mask is None:
            mask = np.triu(np.ones((t, t), dtype=bool), k=1)
            self._mask_cache[t] = mask
        return mask

    def forward(self, x: Tensor) -> Tensor:
        from .tensor import Tensor as T

        b, t, c = x.shape
        qkv = self.c_attn(x)                      # [B, T, 3C]
        q, k, v = qkv.split(3, dim=-1)            # each [B, T, C]

        # [B, T, C] -> [B*H, T, D]
        def heads(tensor: Tensor) -> Tensor:
            return (
                tensor.reshape(b, t, self.n_head, self.head_dim)
                .transpose(1, 2)
                .reshape(b * self.n_head, t, self.head_dim)
            )

        qh, kh, vh = heads(q), heads(k), heads(v)

        scale = 1.0 / math.sqrt(self.head_dim)
        scores = qh @ kh.transpose(-2, -1) * scale          # [B*H, T, T]
        scores = scores.masked_fill(self._causal_mask(t), -1e9)
        att = softmax(scores, axis=-1)
        self.attn_cache = att.data.reshape(b, self.n_head, t, t)
        if self.dropout > 0 and self.training:
            from .tensor import dropout as dropout_fn
            att = dropout_fn(att, self.dropout, True)

        y = att @ vh                                         # [B*H, T, D]
        y = y.reshape(b, self.n_head, t, self.head_dim).transpose(1, 2)
        y = y.reshape(b, t, c)
        return self.c_proj(y)


class MLP(Module):
    def __init__(self, cfg: GPTConfig) -> None:
        super().__init__()
        self.dropout = cfg.dropout
        self.c_fc = Linear(cfg.n_embd, 4 * cfg.n_embd, bias=cfg.bias)
        self.c_proj = Linear(4 * cfg.n_embd, cfg.n_embd, bias=cfg.bias,
                             std=0.02 / math.sqrt(2 * cfg.n_layer))

    def forward(self, x: Tensor) -> Tensor:
        from .tensor import dropout as dropout_fn

        h = gelu(self.c_fc(x))
        if self.dropout > 0 and self.training:
            h = dropout_fn(h, self.dropout, True)
        return self.c_proj(h)


class Block(Module):
    def __init__(self, cfg: GPTConfig) -> None:
        super().__init__()
        self.ln_1 = LayerNorm(cfg.n_embd, eps=1e-5)
        self.attn = CausalSelfAttention(cfg)
        self.ln_2 = LayerNorm(cfg.n_embd, eps=1e-5)
        self.mlp = MLP(cfg)

    def forward(self, x: Tensor) -> Tensor:
        x = x + self.attn(self.ln_1(x))
        x = x + self.mlp(self.ln_2(x))
        return x


class GPT(Module):
    def __init__(self, cfg: GPTConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.block_size = cfg.block_size
        self.wte = Embedding(cfg.vocab_size, cfg.n_embd)
        self.wpe = Embedding(cfg.block_size, cfg.n_embd)
        self.drop = cfg.dropout
        self.h = [Block(cfg) for _ in range(cfg.n_layer)]
        for i, block in enumerate(self.h):
            self.register_module(f"h{i}", block)
        self.ln_f = LayerNorm(cfg.n_embd, eps=1e-5)
        self.head = Linear(cfg.n_embd, cfg.vocab_size, bias=False, std=0.02)
        if cfg.tie_embeddings:
            # Weight tying (Press & Wolf, 2017): the output projection shares
            # the token embedding matrix, saving vocab_size * n_embd parameters.
            self.head.weight = self.wte.weight

        if cfg.bias:
            self._init_residual_scaled()

    def _init_residual_scaled(self) -> None:
        """GPT-2 initialisation: residual projections scaled by 1/sqrt(2N)."""
        std = 0.02 / math.sqrt(2 * self.cfg.n_layer)
        for block in self.h:
            block.attn.c_proj.weight.data = (
                np.random.randn(*block.attn.c_proj.weight.shape) * std
            ).astype(np.float32)
            block.mlp.c_proj.weight.data = (
                np.random.randn(*block.mlp.c_proj.weight.shape) * std
            ).astype(np.float32)

    # ------------------------------------------------------------------
    def forward(
        self,
        idx: Array,
        targets: Array | None = None,
        capture_attention: bool = False,
    ):
        idx = np.asarray(idx, dtype=np.int64)
        b, t = idx.shape
        assert t <= self.block_size, f"sequence length {t} > block size {self.block_size}"

        from .tensor import dropout as dropout_fn
        from .tensor import cross_entropy

        tok = self.wte(idx)                                   # [B, T, C]
        pos_ids = np.arange(t, dtype=np.int64)[None, :]
        pos = self.wpe(pos_ids)                               # [1, T, C]
        x = tok + pos
        if self.drop > 0 and self.training:
            x = dropout_fn(x, self.drop, True)

        for block in self.h:
            x = block(x)

        x = self.ln_f(x)

        if targets is not None:
            logits = self._logits(x)                          # [B, T, V]
            loss = cross_entropy(
                logits.reshape(b * t, self.cfg.vocab_size),
                targets.reshape(-1),
            )
            return logits, loss

        # Inference: only the last position is needed for generation.
        logits = self._logits(x[:, -1:, :]).reshape(b, -1)
        if capture_attention:
            self.last_attention = [blk.attn.attn_cache for blk in self.h]
        return logits

    def _logits(self, x: Tensor) -> Tensor:
        if self.cfg.tie_embeddings:
            return x @ self.wte.weight.transpose(-2, -1)
        return self.head(x)

    # ------------------------------------------------------------ generation
    def generate(
        self,
        idx: Array,
        max_new_tokens: int = 200,
        temperature: float = 1.0,
        top_k: int | None = None,
        top_p: float | None = None,
        repetition_penalty: float = 1.05,
        no_repeat_ngram: int | None = None,
        seed: int | None = None,
        stop_at: int | None = None,
        callback=None,
    ) -> Array:
        """Autoregressive sampling with temperature / top-k / top-p.

        A memoryless softmax over the next byte can lock onto the single most
        likely continuation (e.g. "def softmax(x):\n" -> a run of spaces) and
        never escape, so two extra knobs are applied to the logits:

        * ``repetition_penalty`` — down-weights tokens already in the context
          (1.0 disables, 1.15 is a good default for code).
        * ``no_repeat_ngram`` — forbids completing an n-gram that already
          appeared, which removes blank-line loops.
        """
        from .tensor import no_grad

        rng = np.random.default_rng(seed)
        idx = np.asarray(idx, dtype=np.int64)
        if idx.ndim == 1:
            idx = idx[None, :]
        was_training = self.training
        self.eval()
        vocab = self.cfg.vocab_size
        try:
            with no_grad():
                for step in range(max_new_tokens):
                    context = idx[:, -self.block_size:]
                    logits = self(context)                       # [B, V]
                    next_logits = logits.data.astype(np.float64).copy()

                    for row in range(next_logits.shape[0]):
                        tokens = idx[row]

                        if repetition_penalty and repetition_penalty != 1.0:
                            recent = np.unique(tokens[-self.block_size:])
                            vals = next_logits[row, recent]
                            next_logits[row, recent] = np.where(
                                vals > 0, vals / repetition_penalty,
                                vals * repetition_penalty)

                        if no_repeat_ngram and no_repeat_ngram > 1 and len(tokens) > no_repeat_ngram:
                            n = int(no_repeat_ngram)
                            prefix = tokens[-(n - 1):] if n > 1 else tokens[:0]
                            banned = _continuations_seen(tokens, prefix, n)
                            if banned:
                                next_logits[row, list(banned)] = -np.inf

                    next_logits /= max(temperature, 1e-5)

                    if top_k is not None and 0 < top_k < vocab:
                        kth = np.sort(next_logits, axis=-1)[:, -top_k][:, None]
                        next_logits[next_logits < kth] = -np.inf

                    if top_p is not None and 0.0 < top_p < 1.0:
                        order = np.argsort(-next_logits, axis=-1)
                        sorted_logits = np.take_along_axis(next_logits, order, axis=-1)
                        probs = _softmax_np(sorted_logits)
                        cumulative = np.cumsum(probs, axis=-1)
                        cut = cumulative - probs > top_p
                        sorted_logits[cut] = -np.inf
                        next_logits = np.empty_like(sorted_logits)
                        np.put_along_axis(next_logits, order, sorted_logits, axis=-1)

                    probs = _softmax_np(next_logits)
                    if not np.isfinite(probs).all() or probs.sum() <= 0:
                        probs = np.full(vocab, 1.0 / vocab)
                    next_tokens = np.array([
                        rng.choice(vocab, p=probs[row] / probs[row].sum())
                        for row in range(probs.shape[0])
                    ], dtype=np.int64)
                    idx = np.concatenate([idx, next_tokens[:, None]], axis=1)
                    if callback is not None:
                        callback(idx)
                    if stop_at is not None and next_tokens[0] == stop_at:
                        break
        finally:
            self.train(was_training)
        return idx

    # ---------------------------------------------------------- persistence
    def state_dict(self) -> dict[str, Array]:
        return {name: p.data.copy() for name, p in self.named_parameters()}

    def load_state_dict(self, state: dict[str, Array], strict: bool = True) -> None:
        own = dict(self.named_parameters())
        if strict:
            missing = set(own) - set(state)
            unexpected = set(state) - set(own)
            if missing or unexpected:
                raise KeyError(f"state mismatch: missing={missing} unexpected={unexpected}")
        for name, param in own.items():
            if name in state:
                param.data = np.asarray(state[name], dtype=np.float32)

    def save(self, path: str, extra: dict | None = None) -> None:
        import os

        payload = {
            "config": self.cfg.to_dict(),
            "state": self.state_dict(),
            "extra": extra or {},
        }
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "wb") as fh:
            np.savez_compressed(fh, **{"__meta__": np.array(json.dumps(
                {k: v for k, v in payload.items() if k != "state"}))}, **payload["state"])

    @classmethod
    def load(cls, path: str) -> tuple["GPT", dict]:
        with np.load(path, allow_pickle=False) as npz:
            meta = json.loads(str(npz["__meta__"]))
            model = cls(GPTConfig.from_dict(meta["config"]))
            state = {k: npz[k] for k in npz.files if k != "__meta__"}
            model.load_state_dict(state, strict=False)
        model.eval()
        return model, meta.get("extra", {})

    def count_parameters(self) -> int:
        return sum(p.size for p in self.parameters())


def _continuations_seen(tokens: Array, prefix: Array, n: int) -> set[int]:
    """Token ids that would complete an n-gram starting with ``prefix``."""
    if len(tokens) < n or len(prefix) != n - 1:
        return set()
    banned: set[int] = set()
    for i in range(len(tokens) - n + 1):
        window = tokens[i:i + n]
        if np.array_equal(window[:n - 1], prefix):
            banned.add(int(window[-1]))
    return banned


def _softmax_np(x: Array) -> Array:
    x = x - x.max(axis=-1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis=-1, keepdims=True)


__all__ = ["GPTConfig", "GPT", "Block", "MLP", "CausalSelfAttention"]
