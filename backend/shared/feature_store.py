"""
Feature Store for Fraud Detection
Offline store: PostgreSQL (historical features)
Online store: Redis (real-time serving)

Ensures training/inference feature parity.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, date
from typing import Optional

import redis.asyncio as aioredis

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")
FEATURE_TTL = 86400  # 24h


_redis_client: Optional[aioredis.Redis] = None


def _parse_date(value) -> Optional[date]:
    """Convert string date to datetime.date object for asyncpg."""
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except Exception:
        return None


async def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = await aioredis.from_url(REDIS_URL, decode_responses=True)
    return _redis_client


async def write_patient_features(patient_id: str, features: dict, conn) -> None:
    """Write patient features to both offline (Postgres) and online (Redis) stores."""
    # Offline: Postgres
    await conn.execute(
        """
        INSERT INTO patient_features (patient_id, claim_count, total_amount, last_claim_date, updated_at)
        VALUES ($1, $2, $3, $4, NOW())
        ON CONFLICT (patient_id) DO UPDATE SET
            claim_count = EXCLUDED.claim_count,
            total_amount = EXCLUDED.total_amount,
            last_claim_date = EXCLUDED.last_claim_date,
            updated_at = NOW()
        """,
        patient_id,
        features.get("claim_count", 0),
        features.get("total_amount", 0.0),
        _parse_date(features.get("last_claim_date")),
    )
    # Online: Redis
    r = await get_redis()
    await r.setex(
        f"features:patient:{patient_id}",
        FEATURE_TTL,
        json.dumps({**features, "updated_at": datetime.utcnow().isoformat()}),
    )


async def write_hospital_features(hospital_id: str, features: dict, conn) -> None:
    """Write hospital features to both stores."""
    await conn.execute(
        """
        INSERT INTO hospital_features (hospital_id, claim_count, avg_amount, fraud_rate, updated_at)
        VALUES ($1, $2, $3, $4, NOW())
        ON CONFLICT (hospital_id) DO UPDATE SET
            claim_count = EXCLUDED.claim_count,
            avg_amount = EXCLUDED.avg_amount,
            fraud_rate = EXCLUDED.fraud_rate,
            updated_at = NOW()
        """,
        hospital_id,
        features.get("claim_count", 0),
        features.get("avg_amount", 0.0),
        features.get("fraud_rate", 0.0),
    )
    r = await get_redis()
    await r.setex(
        f"features:hospital:{hospital_id}",
        FEATURE_TTL,
        json.dumps({**features, "updated_at": datetime.utcnow().isoformat()}),
    )


async def get_patient_features(patient_id: str, conn) -> dict:
    """Retrieve patient features. Checks Redis first, falls back to Postgres."""
    # Online store first
    try:
        r = await get_redis()
        cached = await r.get(f"features:patient:{patient_id}")
        if cached:
            return json.loads(cached)
    except Exception:
        pass

    # Offline store fallback
    row = await conn.fetchrow(
        "SELECT claim_count, total_amount, last_claim_date FROM patient_features WHERE patient_id = $1",
        patient_id,
    )
    if row:
        features = {
            "claim_count": row["claim_count"],
            "total_amount": float(row["total_amount"] or 0),
            "last_claim_date": str(row["last_claim_date"]) if row["last_claim_date"] else None,
        }
        # Warm Redis cache
        try:
            r = await get_redis()
            await r.setex(f"features:patient:{patient_id}", FEATURE_TTL, json.dumps(features))
        except Exception:
            pass
        return features

    return {"claim_count": 0, "total_amount": 0.0, "last_claim_date": None}


async def get_hospital_features(hospital_id: str, conn) -> dict:
    """Retrieve hospital features. Checks Redis first, falls back to Postgres."""
    try:
        r = await get_redis()
        cached = await r.get(f"features:hospital:{hospital_id}")
        if cached:
            return json.loads(cached)
    except Exception:
        pass

    row = await conn.fetchrow(
        "SELECT claim_count, avg_amount, fraud_rate FROM hospital_features WHERE hospital_id = $1",
        hospital_id,
    )
    if row:
        features = {
            "claim_count": row["claim_count"],
            "avg_amount": float(row["avg_amount"] or 0),
            "fraud_rate": float(row["fraud_rate"] or 0),
        }
        try:
            r = await get_redis()
            await r.setex(f"features:hospital:{hospital_id}", FEATURE_TTL, json.dumps(features))
        except Exception:
            pass
        return features

    return {"claim_count": 0, "avg_amount": 0.0, "fraud_rate": 0.0}


async def update_features_after_claim(
    claim_id: str,
    patient_id: str,
    hospital_id: str,
    amount: float,
    conn,
) -> None:
    """Update both feature stores after a claim is processed. Called by fraud agent."""
    # Get current and increment
    pf = await get_patient_features(patient_id, conn)
    hf = await get_hospital_features(hospital_id, conn)

    new_patient = {
        "claim_count": pf["claim_count"] + 1,
        "total_amount": pf["total_amount"] + amount,
        "last_claim_date": datetime.utcnow().date().isoformat(),
    }
    new_hospital = {
        "claim_count": hf["claim_count"] + 1,
        "avg_amount": (hf["avg_amount"] * hf["claim_count"] + amount) / (hf["claim_count"] + 1),
        "fraud_rate": hf["fraud_rate"],  # updated by fraud agent decision
    }

    await write_patient_features(patient_id, new_patient, conn)
    await write_hospital_features(hospital_id, new_hospital, conn)
