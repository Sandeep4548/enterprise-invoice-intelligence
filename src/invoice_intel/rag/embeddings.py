"""Swappable embedding providers (zero-download local default + lazy SentenceTransformers)."""

from __future__ import annotations

import hashlib
import importlib.util
import math
import re
from typing import Protocol

_WORD_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    """Protocol for dense text embedders."""

    model_name: str

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed texts into equal-length L2-normalized float vectors."""


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    return dot


class HashingDenseEmbedder:
    """Zero-download, CPU-friendly signed-hash dense embedder for local dev & tests.

    Uses word + character-trigram hashing into an L2-normalized vector so hybrid
    retrieval works instantly on 8 GB RAM without PyTorch or network downloads.
    """

    def __init__(self, dim: int = 256) -> None:
        self._dim = dim
        self.model_name = f"local-hashing-{dim}"

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _WORD_RE.findall(text.lower())
        features: list[str] = list(tokens)
        for token in tokens:
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    features.append(f"c3:{token[i:i+3]}")
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class SentenceTransformersEmbedder:
    """Optional lazy-loaded Sentence Transformers provider (Kaggle/Colab or opt-in local)."""

    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model: object | None = None

    @staticmethod
    def is_available() -> bool:
        return importlib.util.find_spec("sentence_transformers") is not None

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not self.is_available():
            raise RuntimeError(
                "Optional package 'sentence-transformers' is not installed. "
                "Use HashingDenseEmbedder locally on 8 GB RAM or run dense indexing on Kaggle/Colab."
            )
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

            self._model = SentenceTransformer(self.model_name)
        vectors = self._model.encode(texts, normalize_embeddings=True)  # type: ignore[attr-defined]
        return [list(map(float, row)) for row in vectors]
