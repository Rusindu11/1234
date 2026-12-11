"""
TinyLM: a decoder-only transformer language model implemented in pure NumPy.

Everything here is written by hand - forward pass *and* backward pass. There is
no autograd framework, no PyTorch, no JAX. The backward pass is checked against
finite differences in `gradcheck.py`, which is the test that proves the
hand-derived gradients are correct.

Architecture (GPT-2 style, pre-norm):

    tokens ──► wte + wpe ──► [ LayerNorm → MHA → + ─► LayerNorm → MLP → + ] × L
            ──► LayerNorm ──► wteᵀ (tied embedding) ──► softmax over vocab

Shapes: B = batch, T = sequence length, C = n_embd, H = n_head, V = vocab.
"""

import numpy as np

DTYPE = np.float32


# ----------------------------------------------------------------------------
# building blocks
# ----------------------------------------------------------------------------
def gelu(x):
    """GELU, tanh approximation (as in GPT-2)."""
    c = 0.7978845608028654  # sqrt(2/pi)
    return 0.5 * x * (1.0 + np.tanh(c * (x + 0.044715 * x**3)))


def gelu_backward(x, dy):
    c = 0.7978845608028654
    u = c * (x + 0.044715 * x**3)
    t = np.tanh(u)
    du = c * (1.0 + 3 * 0.044715 * x**2)
    return dy * (0.5 * (1.0 + t) + 0.5 * x * (1.0 - t**2) * du)


def layernorm(x, g, b, eps=1e-5):
    mu = x.mean(-1, keepdims=True)
    xc = x - mu
    var = (xc**2).mean(-1, keepdims=True)
    rstd = 1.0 / np.sqrt(var + eps)
    xhat = xc * rstd
    return xhat * g + b, (xhat, rstd, g)


def layernorm_backward(dy, cache):
    xhat, rstd, g = cache
    flat = dy.reshape(-1, dy.shape[-1])
    dg = (flat * xhat.reshape(-1, xhat.shape[-1])).sum(0)
    db = flat.sum(0)
    dxhat = dy * g
    dx = rstd * (
        dxhat
        - dxhat.mean(-1, keepdims=True)
        - xhat * (dxhat * xhat).mean(-1, keepdims=True)
    )
    return dx, dg, db


def softmax(x):
    m = x.max(-1, keepdims=True)
    e = np.exp(x - m)
    return e / e.sum(-1, keepdims=True)


def softmax_backward(a, da):
    return a * (da - (da * a).sum(-1, keepdims=True))


# ----------------------------------------------------------------------------
# parameter init
# ----------------------------------------------------------------------------
def init_params(cfg, seed=0):
    """Xavier-ish init: N(0, 0.02) with residual projections scaled down."""
    rng = np.random.default_rng(seed)
    V, C, L, T = cfg["vocab_size"], cfg["n_embd"], cfg["n_layer"], cfg["block_size"]
    p = {
        "wte": rng.normal(0, 0.02, (V, C)).astype(DTYPE),
        "wpe": rng.normal(0, 0.01, (T, C)).astype(DTYPE),
    }
    resid_std = 0.02 / np.sqrt(2 * max(L, 1))
    for l in range(L):
        k = f"h{l}."
        p[k + "ln1_g"] = np.ones(C, DTYPE)
        p[k + "ln1_b"] = np.zeros(C, DTYPE)
        p[k + "Wqkv"] = rng.normal(0, 0.02, (C, 3 * C)).astype(DTYPE)
        p[k + "bqkv"] = np.zeros(3 * C, DTYPE)
        p[k + "Wo"] = rng.normal(0, resid_std, (C, C)).astype(DTYPE)
        p[k + "bo"] = np.zeros(C, DTYPE)
        p[k + "ln2_g"] = np.ones(C, DTYPE)
        p[k + "ln2_b"] = np.zeros(C, DTYPE)
        p[k + "Wfc"] = rng.normal(0, 0.02, (C, 4 * C)).astype(DTYPE)
        p[k + "bfc"] = np.zeros(4 * C, DTYPE)
        p[k + "Wproj"] = rng.normal(0, resid_std, (4 * C, C)).astype(DTYPE)
        p[k + "bproj"] = np.zeros(C, DTYPE)
    p["lnf_g"] = np.ones(C, DTYPE)
    p["lnf_b"] = np.zeros(C, DTYPE)
    return p


def num_params(params):
    return int(sum(v.size for v in params.values()))


# ----------------------------------------------------------------------------
# forward
# ----------------------------------------------------------------------------
def _causal_mask(T):
    return np.triu(np.ones((T, T), dtype=bool), k=1)


def forward(params, cfg, idx):
    B, T = idx.shape
    C, H = cfg["n_embd"], cfg["n_head"]
    hd = C // H
    scale = 1.0 / np.sqrt(hd)
    mask = _causal_mask(T)

    x = params["wte"][idx] + params["wpe"][:T][None, :, :]
    cache = {"idx": idx, "T": T, "B": B, "layers": []}

    for l in range(cfg["n_layer"]):
        k = f"h{l}."
        x1, ln1 = layernorm(x, params[k + "ln1_g"], params[k + "ln1_b"])

        qkv = x1 @ params[k + "Wqkv"] + params[k + "bqkv"]
        q, kk, v = qkv[..., :C], qkv[..., C:2 * C], qkv[..., 2 * C:]

        # (B, T, C) -> (B, H, T, hd)
        qh = q.reshape(B, T, H, hd).transpose(0, 2, 1, 3)
        kh = kk.reshape(B, T, H, hd).transpose(0, 2, 1, 3)
        vh = v.reshape(B, T, H, hd).transpose(0, 2, 1, 3)

        scores = (qh @ kh.transpose(0, 1, 3, 2)) * scale      # (B, H, T, T)
        scores = np.where(mask, -1e9, scores)
        att = softmax(scores)
        yh = att @ vh                                          # (B, H, T, hd)
        y = yh.transpose(0, 2, 1, 3).reshape(B, T, C)

        o = y @ params[k + "Wo"] + params[k + "bo"]
        x = x + o

        x2, ln2 = layernorm(x, params[k + "ln2_g"], params[k + "ln2_b"])
        hpre = x2 @ params[k + "Wfc"] + params[k + "bfc"]
        act = gelu(hpre)
        mlp = act @ params[k + "Wproj"] + params[k + "bproj"]
        x = x + mlp

        cache["layers"].append(
            dict(x_in=None, x1=x1, ln1=ln1, q=q, k=kk, v=v,
                 qh=qh, kh=kh, vh=vh, att=att, y=y,
                 ln2=ln2, x2=x2, hpre=hpre, act=act)
        )

    xf, lnf = layernorm(x, params["lnf_g"], params["lnf_b"])
    logits = xf @ params["wte"].T                    # weight tying
    cache["xf"] = xf
    cache["lnf"] = lnf
    cache["x_final"] = x
    return logits, cache


def loss_and_grads(params, cfg, idx, targets):
    """Cross-entropy loss + gradients for every parameter."""
    logits, cache = forward(params, cfg, idx)
    B, T, V = logits.shape

    mx = logits.max(-1, keepdims=True)
    z = logits - mx
    ez = np.exp(z)
    ssum = ez.sum(-1, keepdims=True)
    probs = ez / ssum
    logp = z - np.log(ssum)

    rows = np.arange(B)[:, None]
    cols = np.arange(T)[None, :]
    loss = float(-logp[rows, cols, targets].mean())

    dlogits = probs
    dlogits[rows, cols, targets] -= 1.0
    dlogits /= B * T

    grads = {}

    # ---- tied output projection + final layernorm ----
    flat_dlogits = dlogits.reshape(-1, V)
    grads["wte"] = flat_dlogits.T @ cache["xf"].reshape(-1, cfg["n_embd"])
    dxf = (flat_dlogits @ params["wte"]).reshape(B, T, cfg["n_embd"])
    dx, grads["lnf_g"], grads["lnf_b"] = layernorm_backward(dxf, cache["lnf"])

    # ---- transformer blocks, in reverse ----
    C, H = cfg["n_embd"], cfg["n_head"]
    hd = C // H
    scale = 1.0 / np.sqrt(hd)

    for l in reversed(range(cfg["n_layer"])):
        k = f"h{l}."
        c = cache["layers"][l]

        # x = x_res + mlp(x_norm)
        dmlp = dx
        grads[k + "Wproj"] = c["act"].reshape(-1, 4 * C).T @ dmlp.reshape(-1, C)
        grads[k + "bproj"] = dmlp.reshape(-1, C).sum(0)
        dact = dmlp @ params[k + "Wproj"].T
        dhpre = gelu_backward(c["hpre"], dact)
        grads[k + "Wfc"] = c["x2"].reshape(-1, C).T @ dhpre.reshape(-1, 4 * C)
        grads[k + "bfc"] = dhpre.reshape(-1, 4 * C).sum(0)
        dx2 = dhpre @ params[k + "Wfc"].T
        dxn2, grads[k + "ln2_g"], grads[k + "ln2_b"] = layernorm_backward(dx2, c["ln2"])
        dx_res = dx + dxn2            # residual branch

        # x = x_res + attn(x_norm)
        do = dx_res
        grads[k + "Wo"] = c["y"].reshape(-1, C).T @ do.reshape(-1, C)
        grads[k + "bo"] = do.reshape(-1, C).sum(0)
        dy = do @ params[k + "Wo"].T
        dyh = dy.reshape(B, T, H, hd).transpose(0, 2, 1, 3)

        dvh = c["att"].transpose(0, 1, 3, 2) @ dyh
        datt = dyh @ c["vh"].transpose(0, 1, 3, 2)
        dscores = softmax_backward(c["att"], datt) * scale

        dqh = dscores @ c["kh"]
        dkh = dscores.transpose(0, 1, 3, 2) @ c["qh"]

        dq = dqh.transpose(0, 2, 1, 3).reshape(B, T, C)
        dk_ = dkh.transpose(0, 2, 1, 3).reshape(B, T, C)
        dv = dvh.transpose(0, 2, 1, 3).reshape(B, T, C)
        dqkv = np.concatenate([dq, dk_, dv], axis=-1)

        grads[k + "Wqkv"] = c["x1"].reshape(-1, C).T @ dqkv.reshape(-1, 3 * C)
        grads[k + "bqkv"] = dqkv.reshape(-1, 3 * C).sum(0)
        dx1 = dqkv @ params[k + "Wqkv"].T
        dxn1, grads[k + "ln1_g"], grads[k + "ln1_b"] = layernorm_backward(dx1, c["ln1"])

        dx = dx_res + dxn1

    # ---- embeddings ----
    grads["wte"] += _scatter_add(dx.reshape(-1, C), cache["idx"].reshape(-1), params["wte"].shape[0])
    dwpe = np.zeros_like(params["wpe"])
    dwpe[:T] += dx.sum(axis=0)   # (T, C): one row per position, summed over batch
    grads["wpe"] = dwpe

    return loss, grads


def _scatter_add(dx_flat, idx_flat, V):
    out = np.zeros((V, dx_flat.shape[1]), dtype=DTYPE)
    np.add.at(out, idx_flat, dx_flat)
    return out


# ----------------------------------------------------------------------------
# optimiser: AdamW with global-norm gradient clipping
# ----------------------------------------------------------------------------
class AdamW:
    def __init__(self, params, lr=3e-3, betas=(0.9, 0.95), eps=1e-8, weight_decay=0.1):
        self.lr = lr
        self.b1, self.b2 = betas
        self.eps = eps
        self.wd = weight_decay
        self.m = {k: np.zeros_like(v) for k, v in params.items()}
        self.v = {k: np.zeros_like(v) for k, v in params.items()}
        self.t = 0

    def step(self, params, grads, lr=None, clip=1.0):
        lr = self.lr if lr is None else lr
        self.t += 1

        if clip:
            norm = np.sqrt(sum(float((g.astype(np.float64) ** 2).sum()) for g in grads.values()))
            if norm > clip:
                s = clip / (norm + 1e-12)
                grads = {k: g * s for k, g in grads.items()}

        b1c = 1.0 - self.b1 ** self.t
        b2c = 1.0 - self.b2 ** self.t
        for k, p in params.items():
            g = grads[k]
            self.m[k] = self.b1 * self.m[k] + (1 - self.b1) * g
            self.v[k] = self.b2 * self.v[k] + (1 - self.b2) * (g * g)
            mhat = self.m[k] / b1c
            vhat = self.v[k] / b2c
            if p.ndim >= 2:                      # weight decay only on matrices
                p -= lr * self.wd * p
            p -= lr * mhat / (np.sqrt(vhat) + self.eps)


# ----------------------------------------------------------------------------
# generation
# ----------------------------------------------------------------------------
def sample_tokens(params, cfg, idx, max_new_tokens=120, temperature=0.9, top_k=None, seed=None):
    """Generator version of `generate`: yields one token id at a time."""
    rng = np.random.default_rng(seed)
    out = idx.astype(np.int64).copy()
    for _ in range(max_new_tokens):
        ctx = out[:, -cfg["block_size"]:]
        logits, _ = forward(params, cfg, ctx)
        logits = logits[:, -1, :].astype(np.float64) / max(temperature, 1e-6)

        if top_k is not None and top_k > 0:
            kth = np.partition(logits, -top_k, axis=-1)[:, -top_k]
            logits = np.where(logits < kth[:, None], -np.inf, logits)

        logits -= logits.max(-1, keepdims=True)
        pr = np.exp(logits)
        pr /= pr.sum(-1, keepdims=True)
        nxt = int(rng.choice(pr.shape[-1], p=pr[0]))
        out = np.concatenate([out, np.array([[nxt]])], axis=1)
        yield nxt


def generate(params, cfg, idx, max_new_tokens=120, temperature=0.9, top_k=None, seed=None):
    """Autoregressive sampling. `idx` is a (1, T) int array."""
    rng = np.random.default_rng(seed)
    out = idx.astype(np.int64).copy()
    for _ in range(max_new_tokens):
        ctx = out[:, -cfg["block_size"]:]
        logits, _ = forward(params, cfg, ctx)
        logits = logits[:, -1, :].astype(np.float64) / max(temperature, 1e-6)

        if top_k is not None and top_k > 0:
            kth = np.partition(logits, -top_k, axis=-1)[:, -top_k]
            logits = np.where(logits < kth[:, None], -np.inf, logits)

        logits -= logits.max(-1, keepdims=True)
        p = np.exp(logits)
        p /= p.sum(-1, keepdims=True)
        nxt = rng.choice(p.shape[-1], p=p[0])
        out = np.concatenate([out, np.array([[nxt]])], axis=1)
    return out
