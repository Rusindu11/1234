"""miniGPT — a GPT implementation written from scratch in NumPy.

Nothing here imports PyTorch, JAX or any deep-learning framework: the
autograd engine (``tensor.py``), the layers (``nn.py``), the transformer
(``model.py``), the tokeniser and the training loop are all hand-written so
the whole stack can be read end to end.
"""

from .model import GPT, GPTConfig
from .nn import AdamW, Embedding, LayerNorm, Linear, Module, lr_schedule
from .tensor import Tensor, cross_entropy, no_grad, softmax
from .bpetok import BPETokenizer
from .tokenizer import ByteTokenizer, CharTokenizer, load_tokenizer

__version__ = "1.0.0"

__all__ = [
    "GPT",
    "GPTConfig",
    "Tensor",
    "AdamW",
    "Module",
    "Linear",
    "Embedding",
    "LayerNorm",
    "lr_schedule",
    "cross_entropy",
    "softmax",
    "no_grad",
    "BPETokenizer",
    "ByteTokenizer",
    "CharTokenizer",
    "load_tokenizer",
]
