"""A tiny reverse-mode automatic differentiation engine built on NumPy.

Everything in this repository (GPT-2 style transformer, training loop,
sampling) is expressed with the ``Tensor`` class below.  There is no
PyTorch / JAX / TensorFlow anywhere: the forward pass is plain NumPy and
the backward pass is a topological walk over a dynamically built graph.

Design notes
------------
* ``Tensor.data`` is always a ``float32`` NumPy array.
* Integer token ids are *not* Tensors.  They stay as ``np.int64`` arrays and
  only become Tensors inside ``Embedding.__call__`` (a differentiable
  lookup table).
* Every operation returns a new Tensor whose ``_backward`` closure knows how
  to push gradients into its parents.  Gaps in the graph are simply skipped,
  which gives us ``requires_grad=False`` (inference) for free.
* Operations are *fused* where it matters (softmax, cross entropy, layer
  norm) to keep both the graph and the backward pass small.

The public API mirrors a tiny slice of PyTorch:

>>> x = Tensor([[1.0, 2.0], [3.0, 4.0]], requires_grad=True)
>>> loss = (x * x).sum()
>>> loss.backward()
>>> x.grad
array([[2., 4.],
       [6., 8.]], dtype=float32)
"""

from __future__ import annotations

import contextlib
import sys

import numpy as np

Array = np.ndarray

# Long graphs (e.g. 32 x 512 token batches) can produce deep recursion chains.
sys.setrecursionlimit(max(sys.getrecursionlimit(), 10000))

_GRAD_ENABLED = [True]


@contextlib.contextmanager
def no_grad():
    """Disable graph construction inside the block (inference mode)."""
    prev = _GRAD_ENABLED[0]
    _GRAD_ENABLED[0] = False
    try:
        yield
    finally:
        _GRAD_ENABLED[0] = prev


def is_grad_enabled() -> bool:
    return _GRAD_ENABLED[0]


def _dtype(*tensors) -> type:
    """float64 for this operation if any input asked for it, else float32."""
    for t in tensors:
        if isinstance(t, Tensor) and (t.data.dtype == np.float64 or t.cast is np.float64):
            return np.float64
    return np.float32


def _to_float(x) -> Array:
    if isinstance(x, Tensor):
        return x.data
    return np.asarray(x, dtype=np.float32)


def _unbroadcast(grad: Array, shape: tuple) -> Array:
    """Sum ``grad`` down to ``shape`` (inverse of broadcasting)."""
    if grad.shape == shape:
        return grad
    # Sum leading dimensions that were added by broadcasting.
    while grad.ndim > len(shape):
        grad = grad.sum(axis=0)
    for axis, size in enumerate(shape):
        if size == 1 and grad.shape[axis] != 1:
            grad = grad.sum(axis=axis, keepdims=True)
    return grad


class Tensor:
    """An n-dimensional array plus a (lazily built) gradient graph."""

    # NOTE: deliberately no ``__slots__``.  With slots plus ``__hash__`` the
    # instance hash falls back to the integer id, which Python recycles once
    # an intermediate tensor is garbage collected -> possible collisions in
    # the backward() accumulation dict.  Default (identity) hashing avoids it.

    def __init__(self, data, requires_grad: bool = False, *, _op: str = "",
                 cast=None):
        arr = np.asarray(data)
        # Like PyTorch, preserve float64 inputs; everything else is float32.
        dtype = np.float64 if arr.dtype == np.float64 else np.float32
        self.data = np.asarray(arr, dtype=dtype)
        self.cast = cast
        self.grad: Array | None = None
        self.requires_grad = bool(requires_grad)
        self._backward = lambda: None
        self._prev: tuple[Tensor, ...] = ()
        self._op = _op
    # ------------------------------------------------------------------ info
    @property
    def shape(self) -> tuple:
        return self.data.shape

    @property
    def ndim(self) -> int:
        return self.data.ndim

    @property
    def size(self) -> int:
        return self.data.size

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        body = np.array2string(self.data, precision=4, separator=", ")
        flag = ", requires_grad=True" if self.requires_grad else ""
        return f"Tensor({body}{flag})"

    def __len__(self) -> int:
        return len(self.data)

    # ------------------------------------------------------------- utilities
    def numpy(self) -> Array:
        return self.data

    def detach(self) -> "Tensor":
        return Tensor(self.data.copy())

    def zero_grad(self) -> None:
        self.grad = None

    def _acc_grad(self, g: Array) -> None:
        if not self.requires_grad:
            return
        dtype = np.float64 if (self.data.dtype == np.float64 or self.cast is np.float64) else np.float32
        g = _unbroadcast(np.asarray(g, dtype=dtype), self.data.shape)
        self.grad = g.copy() if self.grad is None else self.grad + g

    def double(self) -> "Tensor":
        """A float64 view of this tensor (used for numeric gradient checks).

        Assigning ``p.data = p.double().data`` to every module keeps the
        *forward* pass in double precision as well, which is what finite
        differences need.  Training itself always runs in float32.
        """
        out = Tensor(self.data.astype(np.float64), _op="double", cast=np.float64)
        out.requires_grad = self.requires_grad
        out._prev = (self,) if self.requires_grad else ()
        out._backward = lambda: self._acc_grad(out.grad)
        return out

    @classmethod
    def _from(cls, data: Array, inputs: tuple, backward, op: str) -> "Tensor":
        dtype = _dtype(*inputs)
        data = np.asarray(data)
        if dtype is np.float64 and data.dtype != np.float64:
            data = data.astype(np.float64)      # keep whole subgraph in float64
        out = cls(data, _op=op, cast=dtype)
        live = tuple(t for t in inputs if t.requires_grad)
        if _GRAD_ENABLED[0] and live:
            out.requires_grad = True
            out._prev = live
            out._backward = backward
        return out

    # --------------------------------------------------------------- backward
    def backward(self, grad: Array | None = None) -> None:
        """Backpropagate from this tensor through the whole graph.

        Engine (identical in spirit to PyTorch's autograd):

        1. Collect all live nodes in reverse topological order.
        2. Seed this node's gradient.
        3. For every intermediate node, *accumulate* the gradients its children
           produced (children always precede parents in reverse-topo order),
           run its closure, then drop the buffer.

        Accumulating before every closure call is what keeps the graph
        numerically safe against diamond-shaped sub-graphs: a closure is never
        invoked with a partial gradient.
        """
        if grad is None:
            if self.size != 1:
                raise ValueError(
                    f"backward() without an explicit gradient requires a scalar, "
                    f"got shape {self.shape}"
                )
            grad = np.ones_like(self.data)
        grad = np.asarray(grad, dtype=self.data.dtype)

        topo: list[Tensor] = []
        seen: set[int] = set()

        def build(node: "Tensor") -> None:
            if id(node) in seen:
                return
            seen.add(id(node))
            for parent in node._prev:
                build(parent)
            topo.append(node)

        build(self)

        # keyed by object (Tensor has __slots__, so it is hashable by identity)
        acc: dict = {self: grad}

        for node in reversed(topo):
            g = acc.pop(node, None)
            if g is None:
                continue
            # The node's gradient is complete at this point (all children have
            # been visited), so its closure can safely read ``out.grad``.
            node.grad = g if node.grad is None else node.grad + g
            if not node._prev:
                continue          # leaf / parameter: keep the accumulated grad
            parents = node._prev
            node._backward()
            # Free the graph as we go: this breaks the node <-> closure
            # reference cycles so Python can reclaim intermediate arrays
            # immediately instead of waiting for a cyclic GC pass.  Without
            # this a 24x128 batch leaks ~600 MB per step.
            node._prev = ()
            node._backward = None
            if node is not self:
                node.grad = None
            for parent in parents:
                if parent.grad is None:
                    continue
                acc[parent] = acc[parent] + parent.grad if parent in acc else parent.grad
                parent.grad = None

    # ------------------------------------------------------------ arithmetic
    def __add__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad)
            if other.requires_grad:
                other._acc_grad(out.grad)

        out = Tensor._from(self.data + other.data, (self, other), bw, "add")
        return out

    __radd__ = __add__

    def __neg__(self):
        return self * -1.0

    def __sub__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)
        return self + (-other)

    def __rsub__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)
        return other + (-self)

    def __mul__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * other.data)
            if other.requires_grad:
                other._acc_grad(out.grad * self.data)

        out = Tensor._from(self.data * other.data, (self, other), bw, "mul")
        return out

    __rmul__ = __mul__

    def __truediv__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)
        return self * other ** -1.0

    def __rtruediv__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)
        return other * self ** -1.0

    def __pow__(self, exponent: float):
        exponent = float(exponent)

        # NumPy's float32 ``**`` on a Python scalar is astonishingly slow
        # (~80x slower than a multiply), so special-case the exponents we use.
        if exponent == 2.0:
            return self * self
        if exponent == 3.0:
            return self * self * self
        if exponent == 1.0:
            return self * 1.0
        if exponent == 0.5:
            data = np.sqrt(self.data)

            def bw_sqrt():
                if self.requires_grad:
                    self._acc_grad(out.grad * 0.5 / data)

            out = Tensor._from(data, (self,), bw_sqrt, "sqrt")
            return out

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * exponent * np.power(self.data, exponent - 1.0))

        out = Tensor._from(np.power(self.data, exponent), (self,), bw, "pow")
        return out

    # ------------------------------------------------------------- matmul etc
    def __matmul__(self, other):
        other = other if isinstance(other, Tensor) else Tensor(other)

        def bw():
            if self.requires_grad:
                g = out.grad
                gself = g @ np.swapaxes(other.data, -1, -2)
                self._acc_grad(gself)
            if other.requires_grad:
                g = out.grad
                gother = np.swapaxes(self.data, -1, -2) @ g
                other._acc_grad(gother)

        out = Tensor._from(self.data @ other.data, (self, other), bw, "matmul")
        return out

    def __getitem__(self, idx):
        def bw():
            if self.requires_grad:
                g = np.zeros_like(self.data)
                np.add.at(g, idx, out.grad)
                self._acc_grad(g)

        out = Tensor._from(self.data[idx], (self,), bw, "getitem")
        return out

    def reshape(self, *shape) -> "Tensor":
        if len(shape) == 1 and isinstance(shape[0], (tuple, list)):
            shape = tuple(shape[0])
        shape = tuple(int(s) for s in shape)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad.reshape(self.data.shape))

        out = Tensor._from(self.data.reshape(shape), (self,), bw, "reshape")
        return out

    def transpose(self, dim0: int = -2, dim1: int = -1) -> "Tensor":
        axes = list(range(self.ndim))
        axes[dim0], axes[dim1] = axes[dim1], axes[dim0]

        def bw():
            if self.requires_grad:
                self._acc_grad(np.transpose(out.grad, axes))

        out = Tensor._from(np.transpose(self.data, axes), (self,), bw, "transpose")
        return out

    @property
    def T(self) -> "Tensor":
        return self.transpose()

    # ------------------------------------------------------------- reductions
    def sum(self, axis=None, keepdims: bool = False) -> "Tensor":
        def bw():
            if self.requires_grad:
                g = out.grad
                if axis is not None and not keepdims:
                    g = np.expand_dims(g, axis)
                self._acc_grad(np.broadcast_to(g, self.data.shape))

        out = Tensor._from(
            self.data.sum(axis=axis, keepdims=keepdims), (self,), bw, "sum"
        )
        return out

    def mean(self, axis=None, keepdims: bool = False) -> "Tensor":
        if axis is None:
            n = self.size
        elif isinstance(axis, tuple):
            n = int(np.prod([self.data.shape[a] for a in axis]))
        else:
            n = self.data.shape[axis]
        return self.sum(axis=axis, keepdims=keepdims) * (1.0 / n)

    def __float__(self) -> float:
        return float(self.data)

    # ------------------------------------------------------------ activations
    def exp(self) -> "Tensor":
        e = np.exp(self.data)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * e)

        out = Tensor._from(e, (self,), bw, "exp")
        return out

    def log(self) -> "Tensor":
        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad / self.data)

        out = Tensor._from(np.log(self.data), (self,), bw, "log")
        return out

    def tanh(self) -> "Tensor":
        t = np.tanh(self.data)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * (1.0 - t * t))

        out = Tensor._from(t, (self,), bw, "tanh")
        return out

    # ------------------------------------------------------------ convenience
    def clamp_min(self, value: float) -> "Tensor":
        mask = self.data >= value

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * mask)

        out = Tensor._from(np.maximum(self.data, value), (self,), bw, "clamp_min")
        return out

    def masked_fill(self, mask: Array, value: float) -> "Tensor":
        mask = np.asarray(mask, dtype=bool)

        def bw():
            if self.requires_grad:
                self._acc_grad(out.grad * (~mask))

        out = Tensor._from(np.where(mask, np.float32(value), self.data), (self,), bw, "masked_fill")
        return out

    def split(self, parts: int, dim: int = -1) -> list["Tensor"]:
        """Split evenly along ``dim`` into ``parts`` views (gradient-aware)."""
        size = self.data.shape[dim]
        assert size % parts == 0, f"{size} not divisible by {parts}"
        step = size // parts
        slices = []
        for i in range(parts):
            idx = [slice(None)] * self.ndim
            idx[dim] = slice(i * step, (i + 1) * step)
            slices.append(self[tuple(idx)])
        return slices

    def contiguous(self) -> "Tensor":  # API parity; NumPy is always contiguous
        return self


# ---------------------------------------------------------------------------
# Fused functional ops.  Fusing keeps the graph small and the backward pass
# numerically stable (e.g. cross entropy works directly on logits).
# ---------------------------------------------------------------------------


def log_softmax(x: Tensor, axis: int = -1) -> Tensor:
    data = x.data
    shifted = data - data.max(axis=axis, keepdims=True)
    logsumexp = np.log(np.exp(shifted).sum(axis=axis, keepdims=True))
    out_data = shifted - logsumexp

    def bw():
        if x.requires_grad:
            g = out.grad
            x._acc_grad(g - np.exp(out_data) * g.sum(axis=axis, keepdims=True))

    out = Tensor._from(out_data, (x,), bw, "log_softmax")
    return out


def softmax(x: Tensor, axis: int = -1) -> Tensor:
    data = x.data
    shifted = data - data.max(axis=axis, keepdims=True)
    e = np.exp(shifted)
    probs = e / e.sum(axis=axis, keepdims=True)

    def bw():
        if x.requires_grad:
            g = out.grad
            x._acc_grad(probs * (g - (g * probs).sum(axis=axis, keepdims=True)))

    out = Tensor._from(probs, (x,), bw, "softmax")
    return out


def cross_entropy(logits: Tensor, targets: Array) -> Tensor:
    """Mean token-level cross entropy.

    ``logits`` : [N, V] unnormalised scores
    ``targets``: [N] integer ids
    """
    targets = np.asarray(targets, dtype=np.int64).reshape(-1)
    n, vocab = logits.data.shape
    assert targets.shape[0] == n, (targets.shape, logits.shape)

    data = logits.data
    shifted = data - data.max(axis=1, keepdims=True)
    expd = np.exp(shifted)
    denom = expd.sum(axis=1, keepdims=True)
    log_probs = shifted - np.log(denom)
    nll = -log_probs[np.arange(n), targets]
    loss = np.asarray(nll.mean(), dtype=logits.data.dtype)

    def bw():
        if logits.requires_grad:
            g = np.exp(log_probs)
            g[np.arange(n), targets] -= 1.0
            logits._acc_grad((g / n) * float(np.asarray(out.grad).reshape(-1)[0]))

    out = Tensor._from(np.asarray(loss), (logits,), bw, "cross_entropy")
    return out


def layer_norm(x: Tensor, weight: Tensor, bias: Tensor, eps: float = 1e-5) -> Tensor:
    """Layer normalisation over the last axis, fused."""
    mu = x.data.mean(axis=-1, keepdims=True)
    var = x.data.var(axis=-1, keepdims=True)
    inv_std = 1.0 / np.sqrt(var + eps)
    xhat = (x.data - mu) * inv_std
    out_data = xhat * weight.data + bias.data

    def bw():
        g = out.grad
        if weight.requires_grad:
            weight._acc_grad((g * xhat).reshape(-1, xhat.shape[-1]).sum(axis=0))
        if bias.requires_grad:
            bias._acc_grad(g.reshape(-1, xhat.shape[-1]).sum(axis=0))
        if x.requires_grad:
            gxhat = g * weight.data
            m = gxhat.shape[-1]
            gx = (inv_std / m) * (
                m * gxhat
                - gxhat.sum(axis=-1, keepdims=True)
                - xhat * (gxhat * xhat).sum(axis=-1, keepdims=True)
            )
            x._acc_grad(gx)

    out = Tensor._from(out_data, (x, weight, bias), bw, "layer_norm")
    return out


def gelu(x: Tensor) -> Tensor:
    """Gaussian Error Linear Unit (tanh approximation, as in GPT-2)."""
    xd = x.data
    c = np.float32(np.sqrt(2.0 / np.pi))
    x3 = xd * xd * xd                      # x**3 is pathologically slow in NumPy
    inner_data = c * (xd + 0.044715 * x3)
    tanh_inner = np.tanh(inner_data)
    out_data = 0.5 * xd * (1.0 + tanh_inner)

    def bw():
        if x.requires_grad:
            d_inner = c * (1.0 + 3 * 0.044715 * xd * xd)
            grad = 0.5 * (1.0 + tanh_inner) + 0.5 * xd * (1.0 - tanh_inner * tanh_inner) * d_inner
            x._acc_grad(out.grad * grad)

    out = Tensor._from(out_data, (x,), bw, "gelu")
    return out


def dropout(x: Tensor, p: float, training: bool = True) -> Tensor:
    if not training or p <= 0.0:
        return x
    keep = 1.0 - p
    mask = (np.random.rand(*x.data.shape) < keep).astype(np.float32) / keep

    def bw():
        if x.requires_grad:
            x._acc_grad(out.grad * mask)

    out = Tensor._from(x.data * mask, (x,), bw, "dropout")
    return out


def concatenate(tensors: list[Tensor], axis: int = -1) -> Tensor:
    assert tensors
    data = np.concatenate([t.data for t in tensors], axis=axis)
    sizes = [t.data.shape[axis] for t in tensors]

    def bw():
        start = 0
        for t, size in zip(tensors, sizes):
            if t.requires_grad:
                idx = [slice(None)] * data.ndim
                idx[axis] = slice(start, start + size)
                t._acc_grad(out.grad[tuple(idx)])
            start += size

    out = Tensor._from(data, tuple(tensors), bw, "concatenate")
    return out


__all__ = [
    "Tensor",
    "Array",
    "no_grad",
    "is_grad_enabled",
    "log_softmax",
    "softmax",
    "cross_entropy",
    "layer_norm",
    "gelu",
    "dropout",
    "concatenate",
]
