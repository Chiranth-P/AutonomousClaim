"""
RAG Pipeline — Multi-policy Qdrant retrieval
Ingests 3 policy documents (basic, premium, corporate) with metadata tags.
Supports filtering by plan type during retrieval.
Falls back to keyword search if embeddings unavailable.
"""
from __future__ import annotations
import os, re, json
from pathlib import Path
from typing import Optional

QDRANT_URL      = os.getenv("QDRANT_URL", "http://qdrant:6333")
COLLECTION_NAME = "policy_clauses"
EMBEDDING_DIM   = 384

_embedder = None
_qdrant   = None
_chunks   = []   # in-memory fallback


def _load_embedder():
    global _embedder
    if _embedder is not None:
        return _embedder
    try:
        from sentence_transformers import SentenceTransformer
        print("[rag] loading all-MiniLM-L6-v2...")
        _embedder = SentenceTransformer("all-MiniLM-L6-v2")
        print("[rag] embedding model ready")
    except Exception as e:
        print(f"[rag] embedder unavailable: {e} — keyword fallback active")
        _embedder = None
    return _embedder


def _get_qdrant():
    global _qdrant
    if _qdrant is None:
        try:
            from qdrant_client import QdrantClient
            _qdrant = QdrantClient(url=QDRANT_URL, timeout=5)
        except Exception as e:
            print(f"[rag] Qdrant unavailable: {e}")
    return _qdrant


def _parse_chunk_metadata(text: str) -> dict:
    """Extract metadata tags from chunk text."""
    meta = {"section": "GENERAL", "clause_id": "", "category": "general", "plan": "all"}
    for line in text.split("\n")[:6]:
        line = line.strip()
        if m := re.match(r'\[SECTION:\s*(.+?)\]', line):
            meta["section"] = m.group(1)
        elif m := re.match(r'\[CLAUSE_ID:\s*(.+?)\]', line):
            meta["clause_id"] = m.group(1)
        elif m := re.match(r'\[CATEGORY:\s*(.+?)\]', line):
            meta["category"] = m.group(1)
        elif m := re.match(r'\[PLAN:\s*(.+?)\]', line):
            meta["plan"] = m.group(1)
    return meta


def _load_all_policies() -> list[dict]:
    """Load all 3 policy documents and return chunks with metadata."""
    policy_files = [
        ("basic",     "policy_basic.txt"),
        ("premium",   "policy_premium.txt"),
        ("corporate", "policy_corporate.txt"),
        ("general",   "policy_document.txt"),
    ]
    search_dirs = [Path("/app/data"), Path("data"), Path("/app/shared")]
    all_chunks  = []

    for plan_type, filename in policy_files:
        text = None
        for d in search_dirs:
            p = d / filename
            if p.exists():
                text = p.read_text()
                print(f"[rag] loaded {filename} ({len(text)} chars)")
                break

        if not text:
            continue

        # Split into chunks at section boundaries or every 350 chars
        sections = re.split(r'\n(?=\[SECTION:)', text)
        for section in sections:
            # Further split long sections into smaller chunks
            if len(section) > 400:
                sentences = re.split(r'(?<=[.!?])\s+', section)
                current   = ""
                for s in sentences:
                    if len(current) + len(s) > 350 and current:
                        meta = _parse_chunk_metadata(current)
                        meta["plan"] = meta.get("plan", plan_type)
                        meta["source_file"] = filename
                        all_chunks.append({"text": current.strip(), "metadata": meta})
                        current = s
                    else:
                        current += " " + s
                if current.strip():
                    meta = _parse_chunk_metadata(current)
                    meta["plan"] = meta.get("plan", plan_type)
                    meta["source_file"] = filename
                    all_chunks.append({"text": current.strip(), "metadata": meta})
            else:
                if section.strip():
                    meta = _parse_chunk_metadata(section)
                    meta["plan"] = meta.get("plan", plan_type)
                    meta["source_file"] = filename
                    all_chunks.append({"text": section.strip(), "metadata": meta})

    print(f"[rag] total chunks: {len(all_chunks)}")
    return all_chunks


def setup_rag() -> bool:
    global _chunks
    _chunks = _load_all_policies()

    embedder = _load_embedder()
    qdrant   = _get_qdrant()

    if not embedder or not qdrant:
        print(f"[rag] keyword-search mode ({len(_chunks)} chunks)")
        return False

    try:
        from qdrant_client.models import Distance, VectorParams, PointStruct
        import numpy as np

        existing = [c.name for c in qdrant.get_collections().collections]
        if COLLECTION_NAME not in existing:
            qdrant.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
            )

        count = qdrant.count(COLLECTION_NAME).count
        if count > 0:
            print(f"[rag] collection has {count} chunks — skipping ingestion")
            return True

        texts      = [c["text"] for c in _chunks]
        embeddings = embedder.encode(texts, batch_size=16, show_progress_bar=False)

        points = [
            PointStruct(
                id=i,
                vector=embeddings[i].tolist(),
                payload={
                    "text":        c["text"],
                    "chunk_id":    i,
                    "section":     c["metadata"].get("section", ""),
                    "clause_id":   c["metadata"].get("clause_id", ""),
                    "category":    c["metadata"].get("category", ""),
                    "plan":        c["metadata"].get("plan", "all"),
                    "source_file": c["metadata"].get("source_file", ""),
                }
            )
            for i, c in enumerate(_chunks)
        ]
        qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
        print(f"[rag] ingested {len(points)} chunks from {len(set(c['metadata']['source_file'] for c in _chunks))} policy files")
        return True

    except Exception as e:
        print(f"[rag] setup error: {e} — keyword fallback")
        return False


def _keyword_search(query: str, plan_filter: str = "all", top_k: int = 4) -> list[dict]:
    """TF keyword fallback with optional plan filtering."""
    query_words = set(re.findall(r'\w+', query.lower()))
    scored = []
    for c in _chunks:
        if plan_filter != "all" and c["metadata"].get("plan") not in (plan_filter, "all"):
            continue
        chunk_words = set(re.findall(r'\w+', c["text"].lower()))
        overlap     = len(query_words & chunk_words)
        if overlap > 0:
            scored.append({
                "text":      c["text"],
                "score":     round(overlap / max(len(query_words), 1), 3),
                "chunk_id":  0,
                "clause_id": c["metadata"].get("clause_id", ""),
                "plan":      c["metadata"].get("plan", ""),
                "category":  c["metadata"].get("category", ""),
            })
    scored.sort(key=lambda x: -x["score"])
    return scored[:top_k]


def retrieve_relevant_clauses(
    query: str,
    top_k: int = 4,
    plan_filter: str = "all",
) -> list[dict]:
    """
    Retrieve top-k relevant policy clauses.
    plan_filter: "basic" | "premium" | "corporate" | "all"
    """
    embedder = _load_embedder()
    qdrant   = _get_qdrant()

    if embedder and qdrant:
        try:
            from qdrant_client.models import Filter, FieldCondition, MatchValue
            import numpy as np

            vec = embedder.encode([query], show_progress_bar=False)[0].tolist()

            # Build plan filter if specified
            qfilter = None
            if plan_filter != "all":
                qfilter = Filter(must=[
                    FieldCondition(key="plan", match=MatchValue(value=plan_filter))
                ])

            results = qdrant.search(
                collection_name=COLLECTION_NAME,
                query_vector=vec,
                limit=top_k,
                score_threshold=0.25,
                query_filter=qfilter,
            )

            if not results and plan_filter != "all":
                # Retry without filter
                results = qdrant.search(
                    collection_name=COLLECTION_NAME,
                    query_vector=vec,
                    limit=top_k,
                    score_threshold=0.20,
                )

            return [
                {
                    "text":      r.payload["text"],
                    "score":     round(r.score, 4),
                    "chunk_id":  r.payload.get("chunk_id", 0),
                    "clause_id": r.payload.get("clause_id", ""),
                    "plan":      r.payload.get("plan", ""),
                    "category":  r.payload.get("category", ""),
                }
                for r in results
            ]
        except Exception as e:
            print(f"[rag] search error: {e} — keyword fallback")

    return _keyword_search(query, plan_filter, top_k)
