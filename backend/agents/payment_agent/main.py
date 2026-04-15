"""
AutonomousClaim — Payment Agent
Consumes: claims.payment.processing.requested
Produces: claims.payment.processed, claims.events.all
MVP: Mock UPI payment with UTR generation.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import string
import uuid
from datetime import datetime

import asyncpg
from shared.db.pool import create_pool
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")

app = FastAPI(title="Payment Agent")


class State:
    db: asyncpg.Pool
    producer: AIOKafkaProducer
    consumer: AIOKafkaConsumer

state = State()


def _generate_utr() -> str:
    """Generate a mock UPI Transaction Reference."""
    suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=12))
    return f"UTR{suffix}"


@app.on_event("startup")
async def startup():
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    state.producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v).encode(),
    )
    await state.producer.start()
    state.consumer = AIOKafkaConsumer(
        "claims.payment.processing.requested",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="payment_agent",
        value_deserializer=lambda m: json.loads(m.decode()),
    )
    await state.consumer.start()
    asyncio.create_task(_process())
    print("[payment_agent] started")


@app.on_event("shutdown")
async def shutdown():
    await state.consumer.stop()
    await state.producer.stop()
    await state.db.close()


async def _process():
    async for msg in state.consumer:
        event = msg.value
        claim_id = event.get("claim_id")
        if not claim_id:
            continue
        try:
            await _pay(claim_id, event)
        except Exception as e:
            print(f"[payment_agent] ERROR {claim_id}: {e}")


async def _pay(claim_id: str, event: dict):
    print(f"[payment_agent] processing payment {claim_id}")
    amount = event.get("amount", 0)

    # Simulate payment gateway processing time
    await asyncio.sleep(2.0)

    utr = _generate_utr()
    paid_at = datetime.utcnow().isoformat()

    result = {
        "claim_id": claim_id,
        "amount": amount,
        "utr": utr,
        "payment_mode": "UPI",
        "paid_at": paid_at,
        "status": "SUCCESS",
        "timestamp": paid_at,
    }

    await state.producer.send("claims.payment.processed", value=result, key=claim_id.encode())
    await state.producer.send(
        "claims.events.all",
        value={
            "claim_id": claim_id,
            "agent": "payment_agent",
            "status": "PAYMENT",
            "explanation": f"Payment of ₹{float(amount):,.0f} initiated via UPI. UTR: {utr}",
            "cited_clauses": [],
            "timestamp": paid_at,
            "metadata": {"utr": utr, "amount": amount},
        },
        key=claim_id.encode(),
    )
    print(f"[payment_agent] done {claim_id} UTR={utr}")


@app.get("/health")
async def health():
    return {"status": "ok", "agent": "payment_agent"}
