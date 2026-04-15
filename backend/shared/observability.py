"""
AutonomousClaim — Observability Layer

Tracks:
  1. Decision lineage  — every agent decision with inputs/outputs/latency
  2. OCR metrics       — field extraction accuracy per document type
  3. ML metrics        — fraud score distribution, model confidence
  4. RAG metrics       — retrieval scores, LLM token usage per claim
  5. Pipeline metrics  — end-to-end latency per stage

All metrics are written to:
  - PostgreSQL  (durable, queryable)
  - Redis       (real-time dashboard cache)

Designed for auditability: every claim has a full decision trace.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime
from typing import Any, Optional

import redis.asyncio as aioredis

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
_redis: Optional[aioredis.Redis] = None


async def _get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
    return _redis


# ── Decision Trace ─────────────────────────────────────────────────────────────

async def log_agent_decision(
    conn,
    claim_id: str,
    agent:     str,
    stage:     str,
    inputs:    dict,
    outputs:   dict,
    latency_ms: float,
    decision:  Optional[str] = None,
    confidence: Optional[float] = None,
    metadata:  Optional[dict] = None,
) -> None:
    """
    Log a full agent decision with inputs, outputs, and latency.
    This creates the decision lineage audit trail.
    """
    record = {
        "claim_id":    claim_id,
        "agent":       agent,
        "stage":       stage,
        "inputs":      inputs,
        "outputs":     outputs,
        "latency_ms":  round(latency_ms, 2),
        "decision":    decision,
        "confidence":  confidence,
        "metadata":    metadata or {},
        "timestamp":   datetime.utcnow().isoformat(),
    }

    # Write to Postgres for durability
    try:
        await conn.execute(
            """
            INSERT INTO decision_traces
              (claim_id, agent, stage, inputs, outputs, latency_ms, decision, confidence, metadata)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            claim_id, agent, stage,
            json.dumps(inputs, default=str),
            json.dumps(outputs, default=str),
            latency_ms, decision, confidence,
            json.dumps(metadata or {}, default=str),
        )
    except Exception as e:
        print(f"[observability] DB trace write failed: {e}")

    # Cache in Redis for real-time dashboard (TTL: 1 hour)
    try:
        r = await _get_redis()
        key = f"trace:{claim_id}"
        existing = await r.get(key)
        traces = json.loads(existing) if existing else []
        traces.append(record)
        await r.setex(key, 3600, json.dumps(traces, default=str))
    except Exception as e:
        print(f"[observability] Redis trace write failed: {e}")


async def get_decision_trace(claim_id: str) -> list[dict]:
    """Retrieve full decision trace for a claim."""
    try:
        r = await _get_redis()
        cached = await r.get(f"trace:{claim_id}")
        if cached:
            return json.loads(cached)
    except Exception:
        pass
    return []


# ── OCR Metrics ────────────────────────────────────────────────────────────────

async def log_ocr_metrics(
    conn,
    claim_id:       str,
    doc_type:       str,
    ocr_confidence: float,
    fields_extracted: int,
    fields_total:   int,
    difficulty:     str,
    latency_ms:     float,
) -> None:
    """Track OCR extraction quality metrics."""
    extraction_rate = round(fields_extracted / max(fields_total, 1), 3)
    try:
        await conn.execute(
            """
            INSERT INTO ocr_metrics
              (claim_id, doc_type, ocr_confidence, fields_extracted, fields_total,
               extraction_rate, difficulty, latency_ms)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            claim_id, doc_type, ocr_confidence,
            fields_extracted, fields_total, extraction_rate,
            difficulty, latency_ms,
        )
    except Exception as e:
        print(f"[observability] OCR metrics write failed: {e}")

    # Update running averages in Redis
    try:
        r     = await _get_redis()
        key   = f"metrics:ocr:avg_confidence"
        data  = await r.get(key)
        stats = json.loads(data) if data else {"count": 0, "sum": 0.0}
        stats["count"] += 1
        stats["sum"]   += ocr_confidence
        stats["avg"]    = round(stats["sum"] / stats["count"], 3)
        await r.set(key, json.dumps(stats))
    except Exception:
        pass


# ── ML Metrics ─────────────────────────────────────────────────────────────────

async def log_ml_metrics(
    conn,
    claim_id:     str,
    model_name:   str,
    score:        float,
    risk_level:   str,
    top_features: list[dict],
    latency_ms:   float,
) -> None:
    """Track ML model inference metrics."""
    try:
        await conn.execute(
            """
            INSERT INTO ml_metrics
              (claim_id, model_name, score, risk_level, top_features, latency_ms)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            claim_id, model_name, score, risk_level,
            json.dumps(top_features, default=str), latency_ms,
        )
    except Exception as e:
        print(f"[observability] ML metrics write failed: {e}")

    # Score distribution in Redis
    try:
        r   = await _get_redis()
        key = f"metrics:fraud:score_dist"
        bucket = "high" if score > 0.65 else "medium" if score > 0.35 else "low"
        await r.hincrby(key, bucket, 1)
        await r.hincrby(key, "total", 1)
    except Exception:
        pass


# ── RAG Metrics ────────────────────────────────────────────────────────────────

async def log_rag_metrics(
    conn,
    claim_id:       str,
    query:          str,
    chunks_retrieved: int,
    top_score:      float,
    llm_tokens:     int,
    llm_cost_usd:   float,
    fallback_used:  bool,
    latency_ms:     float,
) -> None:
    """Track RAG pipeline performance."""
    try:
        await conn.execute(
            """
            INSERT INTO rag_metrics
              (claim_id, query_preview, chunks_retrieved, top_score,
               llm_tokens, llm_cost_usd, fallback_used, latency_ms)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            claim_id, query[:200], chunks_retrieved, top_score,
            llm_tokens, llm_cost_usd, fallback_used, latency_ms,
        )
    except Exception as e:
        print(f"[observability] RAG metrics write failed: {e}")

    # Token cost tracking
    try:
        r   = await _get_redis()
        key = "metrics:llm:total_cost_usd"
        await r.incrbyfloat(key, llm_cost_usd)
    except Exception:
        pass


# ── Pipeline Latency ───────────────────────────────────────────────────────────

class StageTimer:
    """Context-manager style timer for pipeline stages."""

    def __init__(self, claim_id: str, stage: str):
        self.claim_id  = claim_id
        self.stage     = stage
        self.start     = 0.0
        self.elapsed   = 0.0

    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, *_):
        self.elapsed = round((time.monotonic() - self.start) * 1000, 2)

    @property
    def ms(self) -> float:
        return self.elapsed


async def log_pipeline_latency(
    conn,
    claim_id:  str,
    stage:     str,
    latency_ms: float,
    status:    str = "ok",
) -> None:
    """Track per-stage latency for the full pipeline."""
    try:
        await conn.execute(
            """
            INSERT INTO pipeline_metrics (claim_id, stage, latency_ms, status)
            VALUES ($1, $2, $3, $4)
            """,
            claim_id, stage, latency_ms, status,
        )
    except Exception as e:
        print(f"[observability] Pipeline metrics write failed: {e}")

    try:
        r   = await _get_redis()
        key = f"metrics:latency:{stage}"
        data  = await r.get(key)
        stats = json.loads(data) if data else {"count": 0, "sum_ms": 0.0, "max_ms": 0.0}
        stats["count"]  += 1
        stats["sum_ms"] += latency_ms
        stats["avg_ms"]  = round(stats["sum_ms"] / stats["count"], 1)
        stats["max_ms"]  = max(stats["max_ms"], latency_ms)
        await r.set(key, json.dumps(stats))
    except Exception:
        pass


# ── System Health Summary ──────────────────────────────────────────────────────

async def get_system_metrics() -> dict:
    """Return current system metrics from Redis for dashboard."""
    try:
        r = await _get_redis()
        ocr_avg  = await r.get("metrics:ocr:avg_confidence")
        fraud_dist = await r.hgetall("metrics:fraud:score_dist")
        total_cost = await r.get("metrics:llm:total_cost_usd")

        stages = ["document_agent", "policy_agent", "fraud_agent", "decision_agent"]
        latencies = {}
        for stage in stages:
            data = await r.get(f"metrics:latency:{stage}")
            if data:
                latencies[stage] = json.loads(data)

        return {
            "ocr": {
                "avg_confidence": json.loads(ocr_avg)["avg"] if ocr_avg else None,
            },
            "fraud": {
                "score_distribution": fraud_dist or {},
            },
            "llm": {
                "total_cost_usd": round(float(total_cost or 0), 4),
            },
            "latency_ms": latencies,
            "timestamp": datetime.utcnow().isoformat(),
        }
    except Exception as e:
        return {"error": str(e)}
