"""
AutonomousClaim — State Tracker
Consumes: claims.events.all
- Persists events to claim_events (if not already by claim-agent)
- Updates claim status in PostgreSQL
- Caches latest state in Redis for BFF fast-reads

This service is the single source of truth for the UI state.
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime

import asyncpg
from shared.db.pool import create_pool
import redis.asyncio as aioredis
from aiokafka import AIOKafkaConsumer
from fastapi import FastAPI
from shared.observability import get_system_metrics, get_decision_trace

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")

app = FastAPI(title="State Tracker")


class State:
    db: asyncpg.Pool
    redis: aioredis.Redis
    consumer: AIOKafkaConsumer

state = State()


@app.on_event("startup")
async def startup():
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    state.redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
    state.consumer = AIOKafkaConsumer(
        "claims.events.all",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="state_tracker",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="earliest",
    )
    await state.consumer.start()
    asyncio.create_task(_process())
    print("[state_tracker] started")


@app.on_event("shutdown")
async def shutdown():
    await state.consumer.stop()
    await state.db.close()
    await state.redis.aclose()


async def _process():
    async for msg in state.consumer:
        event = msg.value
        claim_id = event.get("claim_id")
        if not claim_id:
            continue
        try:
            await _handle(claim_id, event)
        except Exception as e:
            print(f"[state_tracker] ERROR {claim_id}: {e}")


async def _handle(claim_id: str, event: dict):
    status = event.get("status")
    if not status:
        return

    async with state.db.acquire() as conn:
        # Update claim status
        await conn.execute(
            "UPDATE claims SET status = $1, updated_at = NOW() WHERE id = $2",
            status,
            uuid.UUID(claim_id),
        )

    # Cache latest claim state + event list in Redis
    cached_status = {
        "claim_id": claim_id,
        "status": status,
        "agent": event.get("agent"),
        "explanation": event.get("explanation"),
        "cited_clauses": event.get("cited_clauses", []),
        "metadata": event.get("metadata", {}),
        "updated_at": event.get("timestamp", datetime.utcnow().isoformat()),
    }
    await state.redis.setex(
        f"claim:status:{claim_id}",
        300,  # 5-minute TTL
        json.dumps(cached_status),
    )

    # Append to event list cache (invalidate on write so BFF re-fetches fresh)
    await state.redis.delete(f"claim:events:{claim_id}")
    print(f"[state_tracker] {claim_id} → {status}")


@app.get("/claims/{claim_id}/status")
async def get_status(claim_id: str):
    cached = await state.redis.get(f"claim:status:{claim_id}")
    if cached:
        return json.loads(cached)
    async with state.db.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT status, risk_lane, updated_at FROM claims WHERE id = $1",
            uuid.UUID(claim_id),
        )
    if not row:
        from fastapi import HTTPException
        raise HTTPException(404)
    return dict(row)


@app.get("/claims")
async def list_claims(limit: int = 50, offset: int = 0):
    async with state.db.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, patient_id, hospital_id, amount, status, risk_lane, created_at
            FROM claims ORDER BY created_at DESC LIMIT $1 OFFSET $2
            """,
            limit, offset,
        )
    return [dict(r) for r in rows]


@app.get("/stats")
async def stats():
    async with state.db.acquire() as conn:
        rows = await conn.fetch(
            "SELECT status, COUNT(*) as count, SUM(amount) as total FROM claims GROUP BY status"
        )
    return [dict(r) for r in rows]


@app.get("/metrics")
async def get_metrics():
    """System-wide AI metrics from Redis cache."""
    return await get_system_metrics()


@app.get("/claims/{claim_id}/trace")
async def get_trace(claim_id: str):
    """Full decision lineage trace for a claim."""
    return await get_decision_trace(claim_id)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "state_tracker"}
