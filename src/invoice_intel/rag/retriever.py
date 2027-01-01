"""Access-filtered hybrid RAG retriever (BM25 + dense cosine + RRF + citations)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from invoice_intel.rag.bm25 import bm25_rank
from invoice_intel.rag.chunker import DocumentChunk, KnowledgeDocument, chunk_document
from invoice_intel.rag.embeddings import (
    EmbeddingProvider,
    HashingDenseEmbedder,
    cosine_similarity,
)
from invoice_intel.rag.security import build_grounded_prompt, detect_prompt_injection


class RAGQueryRequest(BaseModel):
    """Tenant- and ACL-scoped policy/contract retrieval query."""

    model_config = ConfigDict(extra="forbid")

    organization_id: str
    query: str = Field(min_length=2)
    allowed_scopes: list[str] = Field(default_factory=lambda: ["AP_INTERNAL"])
    supplier_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    include_superseded: bool = False


class RetrievedPassage(BaseModel):
    """Single cited passage with hybrid relevance score and safety flags."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    citation_id: str
    document_id: str
    title: str
    version: str
    source_type: str
    page_number: int
    section_heading: str
    supplier_id: str | None = None
    text: str
    bm25_score: float = 0.0
    dense_score: float = 0.0
    hybrid_score: float
    injection_flagged: bool = False


class RAGQueryResult(BaseModel):
    """Grounded retrieval output with explicit abstention and safety indicators."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str
    has_sufficient_evidence: bool
    answer: str
    passages: list[RetrievedPassage]
    grounded_prompt_preview: str | None = None
    warnings: list[str] = Field(default_factory=list)


class HybridRAGRetriever:
    """In-memory tenant-isolated hybrid retriever combining BM25 + dense vectors via RRF."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider | None = None,
        rrf_k: int = 60,
        min_bm25_or_dense_score: float = 0.22,
    ) -> None:
        self._embedder = embedder or HashingDenseEmbedder()
        self._rrf_k = rrf_k
        self._min_dense = min_bm25_or_dense_score
        self._chunks: list[DocumentChunk] = []
        self._vectors: list[list[float]] = []

    def index_documents(self, docs: list[KnowledgeDocument]) -> int:
        new_chunks: list[DocumentChunk] = []
        for doc in docs:
            new_chunks.extend(chunk_document(doc))
        if not new_chunks:
            return 0
        new_vecs = self._embedder.embed_texts([c.text for c in new_chunks])
        self._chunks.extend(new_chunks)
        self._vectors.extend(new_vecs)
        return len(new_chunks)

    def _pre_filter_indices(self, req: RAGQueryRequest) -> list[int]:
        """Enforce tenant, ACL scope, supplier boundary, and active-version filters BEFORE search."""
        allowed = {s.upper() for s in req.allowed_scopes}
        indices: list[int] = []
        for idx, chunk in enumerate(self._chunks):
            if chunk.organization_id != req.organization_id:
                continue
            if chunk.access_scope.upper() not in allowed:
                continue
            if not req.include_superseded and chunk.status.upper() != "ACTIVE":
                continue
            # Keep global policies (supplier_id is None) and matching supplier contracts ONLY.
            if chunk.supplier_id is not None and (
                req.supplier_id is None
                or chunk.supplier_id.upper() != req.supplier_id.upper()
            ):
                continue
            indices.append(idx)
        return indices

    def query(self, req: RAGQueryRequest) -> RAGQueryResult:
        eligible = self._pre_filter_indices(req)
        if not eligible:
            return RAGQueryResult(
                query=req.query,
                has_sufficient_evidence=False,
                answer=(
                    "Insufficient evidence: no accessible active contracts or policies matched "
                    "the organization, role scope, and supplier filters."
                ),
                passages=[],
            )

        texts = [self._chunks[i].text for i in eligible]
        bm25_hits = bm25_rank(req.query, texts)
        bm25_map = {eligible[local_i]: score for local_i, score in bm25_hits}
        bm25_rank_pos = {eligible[local_i]: rank + 1 for rank, (local_i, _) in enumerate(bm25_hits)}

        q_vec = self._embedder.embed_texts([req.query])[0]
        dense_pairs = [
            (global_i, cosine_similarity(q_vec, self._vectors[global_i]))
            for global_i in eligible
        ]
        dense_pairs.sort(key=lambda item: item[1], reverse=True)
        dense_map = dict(dense_pairs)
        dense_rank_pos = {
            global_i: rank + 1
            for rank, (global_i, score) in enumerate(dense_pairs)
            if score >= self._min_dense
        }

        candidate_ids = set(bm25_rank_pos) | set(dense_rank_pos)
        if not candidate_ids:
            return RAGQueryResult(
                query=req.query,
                has_sufficient_evidence=False,
                answer=(
                    "Insufficient evidence: no active policy or contract passage met the "
                    "minimum relevance threshold for this query."
                ),
                passages=[],
            )

        scored: list[tuple[int, float]] = []
        for global_i in candidate_ids:
            rrf = 0.0
            if global_i in bm25_rank_pos:
                rrf += 1.0 / (self._rrf_k + bm25_rank_pos[global_i])
            if global_i in dense_rank_pos:
                rrf += 1.0 / (self._rrf_k + dense_rank_pos[global_i])
            scored.append((global_i, rrf))
        scored.sort(key=lambda item: item[1], reverse=True)

        warnings: list[str] = []
        passages: list[RetrievedPassage] = []
        for global_i, rrf_score in scored[: req.top_k]:
            chunk = self._chunks[global_i]
            inj_hits = detect_prompt_injection(chunk.text)
            citation_id = (
                f"{chunk.document_id}|v{chunk.version}|p{chunk.page_number}|{chunk.section_heading}"
            )
            if inj_hits:
                warnings.append(
                    f"Potential prompt injection detected in [{citation_id}]; "
                    "passage isolated as untrusted data."
                )
            passages.append(
                RetrievedPassage(
                    citation_id=citation_id,
                    document_id=chunk.document_id,
                    title=chunk.title,
                    version=chunk.version,
                    source_type=chunk.source_type.value,
                    page_number=chunk.page_number,
                    section_heading=chunk.section_heading,
                    supplier_id=chunk.supplier_id,
                    text=chunk.text,
                    bm25_score=round(bm25_map.get(global_i, 0.0), 4),
                    dense_score=round(dense_map.get(global_i, 0.0), 4),
                    hybrid_score=round(rrf_score, 6),
                    injection_flagged=bool(inj_hits),
                )
            )

        top = passages[0]
        answer = (
            f"Based on [{top.citation_id}] ({top.title}, version {top.version}): "
            f"{top.text[:320]}"
        )
        prompt_preview = build_grounded_prompt(
            query=req.query,
            passages=[(p.citation_id, p.text) for p in passages],
        )
        return RAGQueryResult(
            query=req.query,
            has_sufficient_evidence=True,
            answer=answer,
            passages=passages,
            grounded_prompt_preview=prompt_preview,
            warnings=warnings,
        )
