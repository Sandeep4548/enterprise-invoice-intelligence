"""Access-filtered hybrid RAG intelligence for contracts, policies, and SOPs.

Explicitly prohibited from OCR, arithmetic validation, exact duplicate checks,
SQL PO matching, or final payment approval.
"""

from invoice_intel.rag.chunker import DocumentChunk, KnowledgeDocument, chunk_document
from invoice_intel.rag.embeddings import (
    EmbeddingProvider,
    HashingDenseEmbedder,
    SentenceTransformersEmbedder,
)
from invoice_intel.rag.retriever import (
    HybridRAGRetriever,
    RAGQueryRequest,
    RAGQueryResult,
    RetrievedPassage,
)
from invoice_intel.rag.security import build_grounded_prompt, detect_prompt_injection

__all__ = [
    "DocumentChunk",
    "EmbeddingProvider",
    "HashingDenseEmbedder",
    "HybridRAGRetriever",
    "KnowledgeDocument",
    "RAGQueryRequest",
    "RAGQueryResult",
    "RetrievedPassage",
    "SentenceTransformersEmbedder",
    "build_grounded_prompt",
    "chunk_document",
    "detect_prompt_injection",
]
