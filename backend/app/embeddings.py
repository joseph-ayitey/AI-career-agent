"""Text embeddings for the cheap first stage of matching (F3).

The embeddings provider is still an open decision (see README). Until it is made, the
local HashingEmbedder is used: a feature-hashed bag of words and word pairs, computed
in-process. It sends nothing anywhere and costs nothing. It is weaker than a learned
model (it knows "Python" matches "Python", not that "nurse" is close to "carer"), which
is acceptable here because it only orders jobs for the LLM stage, which does the real
assessment.

Adding a real provider means one class with `embed(texts) -> list[list[float]]` and one
line in `get_embedder`.
"""

import hashlib
import math
import re
import unicodedata
from functools import lru_cache
from typing import Protocol

from app.models import EMBEDDING_DIM

_WORD = re.compile(r"[a-z0-9+#]+")

# Short, very common words in EN/ES/CA that say nothing about a job.
STOP_WORDS = frozenset(
    """a an and are as at be by for from has have in is it of on or our the this to we
    will with you your who what all can more about their they them us not but also
    el la los las un una unos unas y o de del en con por para que se su sus al es lo
    como mas más nuestro nuestra tu te le les muy ya i les els amb per que són és dels
    del una uns unes""".split()
)


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def tokens(text: str) -> list[str]:
    words = _WORD.findall(strip_accents(text.lower()))
    return [w for w in words if w not in STOP_WORDS and len(w) > 1]


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    name = "hashing-v1"

    def __init__(self, dim: int = EMBEDDING_DIM) -> None:
        self.dim = dim

    def _index(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        return value % self.dim, (1.0 if (value >> 63) & 1 else -1.0)

    def embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        words = tokens(text)
        features = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
        counts: dict[str, int] = {}
        for f in features:
            counts[f] = counts.get(f, 0) + 1
        for feature, count in counts.items():
            i, sign = self._index(feature)
            vec[i] += sign * (1.0 + math.log(count))  # dampen repeated words
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


@lru_cache
def get_embedder() -> Embedder:
    return HashingEmbedder()
