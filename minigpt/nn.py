"""Neural-network layers and the AdamW optimiser, all written from scratch."""

from __future__ import annotations

import math
from typing import Iterable, Iterator

import numpy as np

from .tensor import Tensor, dropout, layer_norm


class Module:
    """Minimal module system: parameter registration + train/eval switch."""

    def __init__(self) -> None:
        object.__setattr__(self, "_parameters", {})
        object.__setattr__(self, "_modules", {})
        self.training = True

    def __setattr__(self, name: str, value) -> None:
        """Automatically register parameters and sub-modules (like PyTorch)."""
        object.__setattr__(self, name, value)
        params = self.__dict__.get("_parameters")
        modules = self.__dict__.get("_modules")
        if isinstance(value, Tensor):
            if params is not None:
                params[name] = value
            if modules is not None:
                modules.pop(name, None)
        elif isinstance(value, Module):
            if modules is not None:
                modules[name] = value
            if params is not None:
                params.pop(name, None)
        else:
            if params is not None:
                params.pop(name, None)
            if modules is not None:
                modules.pop(name, None)

    # ---------------------------------------------------------- registration
    def register_parameter(self, name: str, param: Tensor | None) -> None:
        self._parameters[name] = param
        object.__setattr__(self, name, param)

    def register_module(self, name: str, module: "Module | None") -> None:
        self._modules[name] = module
        object.__setattr__(self, name, module)

    # ------------------------------------------------------------- traversal
    def named_parameters(self, prefix: str = "", _seen: set | None = None
                         ) -> Iterator[tuple[str, Tensor]]:
        """Depth-first walk.  Tied weights are yielded only once."""
        _seen = set() if _seen is None else _seen
        for name, param in self._parameters.items():
            if param is not None and id(param) not in _seen:
                _seen.add(id(param))
                yield (f"{prefix}.{name}" if prefix else name), param
        for name, module in self._modules.items():
            if module is None:
                continue
            child_prefix = f"{prefix}.{name}" if prefix else name
            yield from module.named_parameters(child_prefix, _seen)

    def parameters(self) -> list[Tensor]:
        return [p for _, p in self.named_parameters()]

    def num_parameters(self, non_embedding: bool = False) -> int:
        total = sum(p.size for p in self.parameters())
        if non_embedding:
            for name, module in self._modules.items():
                if hasattr(module, "weight") and module.weight is not None:
                    if name in ("wte", "wpe"):
                        total -= module.weight.size
        return total

    def train(self, mode: bool = True) -> "Module":
        self.training = mode
        for module in self._modules.values():
            if module is not None:
                module.train(mode)
        return self

    def eval(self) -> "Module":
        return self.train(False)

    def __call__(self, *args, **kwargs):
        return self.forward(*args, **kwargs)

    def forward(self, *args, **kwargs):  # pragma: no cover - abstract
        raise NotImplementedError


def _normal(shape, std: float) -> Tensor:
    return Tensor(np.random.randn(*shape).astype(np.float32) * std, requires_grad=True)


def _zeros(shape) -> Tensor:
    return Tensor(np.zeros(shape, dtype=np.float32), requires_grad=True)


class Linear(Module):
    def __init__(self, in_features: int, out_features: int, bias: bool = True,
                 std: float | None = None) -> None:
        super().__init__()
        std = std if std is not None else 1.0 / math.sqrt(in_features)
        self.weight = _normal((in_features, out_features), std)
        self.bias = _zeros((out_features,)) if bias else None
        self.in_features = in_features
        self.out_features = out_features

    def forward(self, x: Tensor) -> Tensor:
        out = x @ self.weight
        if self.bias is not None:
            out = out + self.bias
        return out

    def extra_repr(self) -> str:
        return f"in={self.in_features}, out={self.out_features}, bias={self.bias is not None}"


class Embedding(Module):
    """Lookup table.  Inputs are integer arrays, outputs are Tensors."""

    def __init__(self, num_embeddings: int, embedding_dim: int) -> None:
        super().__init__()
        self.weight = _normal((num_embeddings, embedding_dim), 0.02)
        self.num_embeddings = num_embeddings
        self.embedding_dim = embedding_dim

    def forward(self, idx: np.ndarray) -> Tensor:
        idx = np.asarray(idx, dtype=np.int64)
        data = self.weight.data[idx]

        def bw() -> None:
            if self.weight.requires_grad:
                g = np.zeros_like(self.weight.data)
                flat_idx = idx.reshape(-1)
                flat_g = out.grad.reshape(-1, self.embedding_dim)
                np.add.at(g, flat_idx, flat_g)
                self.weight._acc_grad(g)

        out = Tensor._from(data, (self.weight,), bw, "embedding")
        return out


class LayerNorm(Module):
    def __init__(self, dim: int, eps: float = 1e-5) -> None:
        super().__init__()
        self.weight = Tensor(np.ones(dim, dtype=np.float32), requires_grad=True)
        self.bias = _zeros((dim,))
        self.eps = eps

    def forward(self, x: Tensor) -> Tensor:
        return layer_norm(x, self.weight, self.bias, self.eps)


class Dropout(Module):
    def __init__(self, p: float) -> None:
        super().__init__()
        self.p = p

    def forward(self, x: Tensor) -> Tensor:
        return dropout(x, self.p, self.training)


class AdamW:
    """Adam with decoupled weight decay (Loshchilov & Hutter, 2019)."""

    def __init__(
        self,
        params: Iterable[Tensor],
        lr: float = 3e-4,
        betas: tuple[float, float] = (0.9, 0.95),
        eps: float = 1e-8,
        weight_decay: float = 0.1,
    ) -> None:
        seen: set[int] = set()
        self.params = []
        for p in params:
            if p.requires_grad and id(p) not in seen:   # weight tying -> dedupe
                seen.add(id(p))
                self.params.append(p)
        self.lr = lr
        self.beta1, self.beta2 = betas
        self.eps = eps
        self.weight_decay = weight_decay
        self.t = 0
        self.m = [np.zeros_like(p.data) for p in self.params]
        self.v = [np.zeros_like(p.data) for p in self.params]

    def zero_grad(self) -> None:
        for p in self.params:
            p.grad = None

    def step(self) -> None:
        self.t += 1
        b1, b2 = self.beta1, self.beta2
        bias1 = 1.0 - b1 ** self.t
        bias2 = 1.0 - b2 ** self.t
        for p, m, v in zip(self.params, self.m, self.v):
            if p.grad is None:
                continue
            g = p.grad
            m *= b1
            m += (1.0 - b1) * g
            v *= b2
            v += (1.0 - b2) * (g * g)
            m_hat = m / bias1
            v_hat = v / bias2
            update = m_hat / (np.sqrt(v_hat) + self.eps)
            if self.weight_decay:
                update = update + self.weight_decay * p.data
            p.data -= (self.lr * update).astype(np.float32)

    def clip_grad_norm(self, max_norm: float) -> float:
        total = 0.0
        for p in self.params:
            if p.grad is not None:
                total += float((p.grad.astype(np.float64) ** 2).sum())
        norm = math.sqrt(total)
        if norm > max_norm:
            scale = max_norm / (norm + 1e-6)
            for p in self.params:
                if p.grad is not None:
                    p.grad *= scale
        return norm

    def set_lr(self, lr: float) -> None:
        self.lr = lr

    def state_dict(self) -> dict:
        return {
            "t": self.t,
            "m": [m.copy() for m in self.m],
            "v": [v.copy() for v in self.v],
        }

    def load_state_dict(self, state: dict) -> None:
        self.t = state["t"]
        self.m = [np.array(m) for m in state["m"]]
        self.v = [np.array(v) for v in state["v"]]


def lr_schedule(step: int, *, max_lr: float, min_lr: float, warmup: int,
                max_steps: int) -> float:
    """Linear warmup followed by cosine decay."""
    if step < warmup:
        return max_lr * (step + 1) / max(1, warmup)
    if step >= max_steps:
        return min_lr
    progress = (step - warmup) / max(1, max_steps - warmup)
    coeff = 0.5 * (1.0 + math.cos(math.pi * progress))
    return min_lr + coeff * (max_lr - min_lr)


__all__ = [
    "Module",
    "Linear",
    "Embedding",
    "LayerNorm",
    "Dropout",
    "AdamW",
    "lr_schedule",
]
