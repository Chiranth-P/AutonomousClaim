"""
AutonomousClaim — Notification Service
Consumes: claims.events.all
- Writes notifications table in PostgreSQL
- MVP: WebSocket only (no FCM)
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from datetime import datetime

import asyncpg
from shared.db.pool import create_pool
from aiokafka import AIOKafkaConsumer
from fastapi import FastAPI

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")

app = FastAPI(title="Notification Service")

STATUS_MESSAGES = {
    "DOCUMENT_PROCESSING": "📄 Your documents are being processed.",
    "POLICY_EVALUATION": "📋 Your claim is under policy evaluation.",
    "FRAUD_SCORING": "🔍 Risk assessment in progress.",
    "DECISION": "⚖️ A decision is being made on your claim.",
    "PAYMENT": "💳 Payment is being processed.",
    "SETTLED": "✅ Your claim has been settled! Payment sent.",
    "REJECTED": "❌ Your claim has been rejected. Check your email for details.",
    "MANUAL_REVIEW": "👤 Your claim has been escalated to a human adjudicator.",
}


class State:
    db: asyncpg.Pool
    consumer: AIOKafkaConsumer

state = State()


@app.on_event("startup")
async def startup():
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    state.consumer = AIOKafkaConsumer(
        "claims.events.all",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="notification_service",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="earliest",
    )
    await state.consumer.start()
    asyncio.create_task(_process())
    print("[notification_service] started")


@app.on_event("shutdown")
async def shutdown():
    await state.consumer.stop()
    await state.db.close()


async def _process():
    async for msg in state.consumer:
        event = msg.value
        claim_id = event.get("claim_id")
        status = event.get("status")
        if not claim_id or not status:
            continue
        try:
            await _notify(claim_id, status, event)
        except Exception as e:
            print(f"[notification_service] ERROR {claim_id}: {e}")


async def _notify(claim_id: str, status: str, event: dict):
    message = STATUS_MESSAGES.get(status, f"Claim status updated: {status}")

    # Fetch patient_id from claims
    async with state.db.acquire() as conn:
        row = await conn.fetchrow("SELECT patient_id FROM claims WHERE id = $1", uuid.UUID(claim_id))
        if not row:
            return
        patient_id = row["patient_id"]
        await conn.execute(
            """
            INSERT INTO notifications (patient_id, claim_id, type, message)
            VALUES ($1, $2, $3, $4)
            """,
            patient_id,
            uuid.UUID(claim_id),
            status.lower(),
            message,
        )
    print(f"[notification_service] notified {patient_id} {status}")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "notification_service"}
