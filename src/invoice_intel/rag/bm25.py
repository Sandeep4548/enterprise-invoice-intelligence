"""Pure-Python Okapi BM25 lexical retrieval optimized for clause IDs and policy terms."""

from __future__ import annotations

import math
import re
from collections import Counter

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def bm25_rank(
    query: str,
    documents: list[str],
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[tuple[int, float]]:
    """Return `(doc_index, score)` sorted descending for positive-scoring matches."""
    if not documents:
        return []
    q_tokens = tokenize(query)
    if not q_tokens:
        return []

    tokenized_docs = [tokenize(doc) for doc in documents]
    doc_lens = [len(d) for d in tokenized_docs]
    avgdl = sum(doc_lens) / max(len(documents), 1)
    n_docs = len(documents)

    df: Counter[str] = Counter()
    tf_list: list[Counter[str]] = []
    for tokens in tokenized_docs:
        counts = Counter(tokens)
        tf_list.append(counts)
        for term in counts:
            df[term] += 1

    scores: list[tuple[int, float]] = []
    for idx, tf in enumerate(tf_list):
        dl = doc_lens[idx]
        if dl == 0:
            continue
        score = 0.0
        for term in q_tokens:
            freq = tf.get(term, 0)
            if freq == 0:
                continue
            doc_freq = df[term]
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = freq + k1 * (1.0 - b + b * dl / max(avgdl, 1e-9))
            score += idf * (freq * (k1 + 1.0)) / denom
        if score > 0.0:
            scores.append((idx, score))

    scores.sort(key=lambda item: item[1], reverse=True)
    return scores
