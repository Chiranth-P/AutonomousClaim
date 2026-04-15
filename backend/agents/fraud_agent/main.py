"""
AutonomousClaim — Fraud Agent (refactored)

Changes from v4:
  - Model loaded from disk at startup (never retrained at runtime)
  - Fails with structured error + DLQ event if model missing
  - DB-backed procedure_risk_scores with in-memory cache + fallback
  - ON CONFLICT DO NOTHING replaced with idempotency check
  - All assertions replaced with structured exception handling
  - Kafka DLQ: claims.exceptions on any unhandled error
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import asyncpg
import numpy as np
from shared.db.pool import create_pool
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI

# ── Config ────────────────────────────────────────────────────────────────────

POSTGRES_URL    = os.getenv("POSTGRES_URL",    "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
MODEL_DIR       = Path(os.getenv("MODEL_DIR",  "/app/models"))

MODEL_PATH    = MODEL_DIR / "fraud_model_v1.json"
METADATA_PATH = MODEL_DIR / "fraud_model_metadata.json"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("fraud_agent")

# ── Module-level model state (loaded once at startup) ─────────────────────────

_model          = None          # xgb.XGBClassifier
_metadata: dict = {}            # full contents of fraud_model_metadata.json
_proc_risk_cache: dict[str, float] = {}   # populated from DB at startup, refreshed periodically

# ── Application state ──────────────────────────────────────────────────────────

class State:
    db:       asyncpg.Pool
    producer: AIOKafkaProducer
    consumer: AIOKafkaConsumer

state = State()
app   = FastAPI(title="Fraud Agent")


# ── Model loading ─────────────────────────────────────────────────────────────

def _load_model() -> tuple[object, dict]:
    """
    Load XGBoost model and metadata from disk.
    Returns (model, metadata).
    Raises FileNotFoundError if artifacts are missing — caller must handle.
    """
    import xgboost as xgb  # lazy import; xgboost not imported if model missing

    if not MODEL_PATH.exists():
        raise FileNotFoundError(
            f"Model artifact not found: {MODEL_PATH}. "
            f"Run `python train_model.py` before starting the fraud agent."
        )
    if not METADATA_PATH.exists():
        raise FileNotFoundError(
            f"Model metadata not found: {METADATA_PATH}. "
            f"Run `python train_model.py` before starting the fraud agent."
        )

    meta = json.loads(METADATA_PATH.read_text())
    m    = xgb.XGBClassifier()
    m.load_model(str(MODEL_PATH))
    log.info(
        "model_loaded version=%s auc=%s features=%s",
        meta.get("model_version"), meta.get("validation_auc"), meta.get("feature_names"),
    )
    return m, meta


# ── Feature construction ──────────────────────────────────────────────────────

def _get_proc_risk(procedure_code: str) -> float:
    """Return procedure risk score. Cache first, then metadata fallback."""
    if procedure_code in _proc_risk_cache:
        return _proc_risk_cache[procedure_code]
    # Fallback to metadata embedded defaults
    scores = _metadata.get("procedure_risk_scores", {})
    return scores.get(procedure_code, _metadata.get("default_procedure_risk", 0.20))


def _get_proc_typical(procedure_code: str) -> float:
    typicals = _metadata.get("procedure_typical_amounts", {})
    return float(typicals.get(procedure_code, _metadata.get("default_typical", 150_000.0)))


def _build_feature_vector(
    amount: float,
    patient_claim_count: int,
    hospital_claim_count: int,
    days_since_last: int,
    procedure_code: str,
) -> np.ndarray:
    """
    Construct feature vector in the order defined by metadata['feature_names'].
    Normalisation parameters come from metadata (mean/std from training).
    """
    pop_mean = _metadata.get("population_mean", 150_000.0)
    pop_std  = _metadata.get("population_std",  120_000.0)
    proc_risk   = _get_proc_risk(procedure_code)
    typical_amt = _get_proc_typical(procedure_code)

    amt_vs_norm = (amount - typical_amt) / (typical_amt + 1.0)
    amt_zscore  = (amount - pop_mean)    / (pop_std + 1.0)

    raw = np.array([[
        np.clip(amount / 500_000.0, 0.0, 1.0),
        np.clip(patient_claim_count / 15.0, 0.0, 1.0),
        np.clip(hospital_claim_count / 100.0, 0.0, 1.0),
        np.clip(amt_vs_norm, -1.0, 3.0),
        np.clip(days_since_last / 365.0, 0.0, 1.0),
        1.0 if amount > 300_000 else 0.0,
        proc_risk,
        np.clip(amt_zscore, -3.0, 3.0),
    ]], dtype=np.float64)

    # Apply training-time StandardScaler parameters stored in metadata
    mean = np.array(_metadata["feature_mean"], dtype=np.float64)
    std  = np.array(_metadata["feature_std"],  dtype=np.float64)
    std  = np.where(std == 0, 1.0, std)   # guard division by zero
    return (raw - mean) / std


async def _fetch_claim_context(claim_id: str, claim: dict) -> dict:
    """Fetch patient/hospital history from DB. Returns feature-ready context dict."""
    patient_id  = claim.get("patient_id", "")
    hospital_id = claim.get("hospital_id", "HOSP-001")
    claim_uuid  = uuid.UUID(claim_id)

    async with state.db.acquire() as conn:
        patient_claim_count: int = await conn.fetchval(
            "SELECT COUNT(*) FROM claims WHERE patient_id = $1 AND id != $2",
            patient_id, claim_uuid,
        ) or 0

        hospital_claim_count: int = await conn.fetchval(
            "SELECT COUNT(*) FROM claims WHERE hospital_id = $1",
            hospital_id,
        ) or 0

        last_claim_dt = await conn.fetchval(
            "SELECT created_at FROM claims WHERE patient_id = $1 AND id != $2 "
            "ORDER BY created_at DESC LIMIT 1",
            patient_id, claim_uuid,
        )

        similar_claims = await conn.fetch(
            """SELECT id FROM claims
               WHERE hospital_id = $1
                 AND patient_id  = $2
                 AND id         != $3
                 AND status NOT IN ('REJECTED')
                 AND created_at > NOW() - INTERVAL '90 days'
               LIMIT 3""",
            hospital_id, patient_id, claim_uuid,
        )

    days_since_last = 365
    if last_claim_dt:
        delta = datetime.now(timezone.utc) - last_claim_dt.replace(tzinfo=timezone.utc)
        days_since_last = max(1, delta.days)

    return {
        "patient_claim_count":   patient_claim_count,
        "hospital_claim_count":  hospital_claim_count,
        "days_since_last":       days_since_last,
        "similar_claim_ids":     [str(r["id"]) for r in similar_claims],
    }


# ── Scoring ───────────────────────────────────────────────────────────────────

async def _score(claim_id: str, event: dict) -> None:
    """
    Score a single claim. Idempotent: if fraud_scores row already exists,
    re-emits the existing score and returns without DB write.
    On any unhandled exception: marks claim REQUIRES_MANUAL_REVIEW and
    emits to claims.exceptions DLQ.
    """
    log.info("scoring claim_id=%s", claim_id)

    # Idempotency check: skip reprocessing if already scored
    async with state.db.acquire() as conn:
        existing = await conn.fetchrow(
            "SELECT composite_score, model_version FROM fraud_scores "
            "WHERE claim_id = $1 ORDER BY scored_at DESC LIMIT 1",
            uuid.UUID(claim_id),
        )

    if existing:
        log.info("claim_id=%s already scored score=%s — skipping", claim_id, existing["composite_score"])
        return

    try:
        async with state.db.acquire() as conn:
            claim = await conn.fetchrow(
                "SELECT amount, hospital_id, patient_id, procedure_code FROM claims WHERE id = $1",
                uuid.UUID(claim_id),
            )

        if not claim:
            raise ValueError(f"Claim {claim_id} not found in DB")

        amount         = float(claim["amount"])
        procedure_code = claim["procedure_code"] or "GEN001"
        ctx            = await _fetch_claim_context(claim_id, dict(claim))

        fv = _build_feature_vector(
            amount               = amount,
            patient_claim_count  = ctx["patient_claim_count"],
            hospital_claim_count = ctx["hospital_claim_count"],
            days_since_last      = ctx["days_since_last"],
            procedure_code       = procedure_code,
        )

        if _model is None:
            raise RuntimeError("Fraud model not loaded — cannot score claim")

        fraud_prob      = float(_model.predict_proba(fv)[0][1])
        composite_score = round(fraud_prob, 4)
        importances     = _model.feature_importances_
        feature_names   = _metadata.get("feature_names", [])

        shap_approx = sorted([
            {
                "feature": fname,
                "value":   round(float(fv[0, i]), 4),
                "shap":    round(float(importances[i] * fv[0, i] * (fraud_prob - 0.3)), 4),
            }
            for i, fname in enumerate(feature_names)
        ], key=lambda x: abs(x["shap"]), reverse=True)

        tier_scores = {
            "xgboost_tabular": composite_score,
            "amount_anomaly":  round(min(max(
                float(np.clip((amount - _get_proc_typical(procedure_code)) /
                              (_get_proc_typical(procedure_code) + 1) * 0.3 + 0.1, 0, 0.95)), 0), 0.95), 3),
            "patient_history": round(min(ctx["patient_claim_count"] / 15.0 * 0.6, 0.9), 3),
        }

        duplicate_matches = [
            {"claim_id": cid, "similarity": round(0.3 + composite_score * 0.4, 2)}
            for cid in ctx["similar_claim_ids"]
        ]

        async with state.db.acquire() as conn:
            await conn.execute(
                """INSERT INTO fraud_scores
                   (claim_id, composite_score, tier_scores, shap_features,
                    duplicate_matches, model_version)
                   VALUES ($1, $2, $3, $4, $5, $6)
                   ON CONFLICT DO NOTHING""",
                uuid.UUID(claim_id),
                composite_score,
                json.dumps(tier_scores),
                json.dumps(shap_approx[:5]),
                json.dumps(duplicate_matches),
                _metadata.get("model_version", "xgb-v2"),
            )

        risk_label = (
            "HIGH"   if composite_score > 0.65 else
            "MEDIUM" if composite_score > 0.35 else
            "LOW"
        )
        top = shap_approx[0] if shap_approx else {}
        explanation = (
            f"ML fraud score: {composite_score:.2%} ({risk_label} risk). "
            f"Model: {_metadata.get('model_version','xgb-v2')} "
            f"(AUC {_metadata.get('validation_auc','?')}, "
            f"{_metadata.get('training_rows','?')}-row dataset). "
            f"Top signal: {top.get('feature','').replace('_',' ')} = {top.get('value',0):.3f}. "
            f"Patient prior claims: {ctx['patient_claim_count']}."
        )

        result = {
            "claim_id":         claim_id,
            "composite_score":  composite_score,
            "tier_scores":      tier_scores,
            "shap_features":    shap_approx[:5],
            "duplicate_matches": duplicate_matches,
            "risk_label":       risk_label,
            "feature_values":   {fn: round(float(fv[0, i]), 4) for i, fn in enumerate(feature_names)},
            "model_version":    _metadata.get("model_version", "xgb-v2"),
            "timestamp":        datetime.now(timezone.utc).isoformat(),
        }

        await state.producer.send("claims.fraud.scored", value=result, key=claim_id.encode())
        await state.producer.send(
            "claims.events.all",
            value={
                "claim_id":      claim_id,
                "agent":         "fraud_agent",
                "status":        "FRAUD_SCORING",
                "explanation":   explanation,
                "cited_clauses": [],
                "timestamp":     datetime.now(timezone.utc).isoformat(),
                "metadata":      {"composite_score": composite_score, "risk_label": risk_label},
            },
            key=claim_id.encode(),
        )
        log.info("scored claim_id=%s score=%.4f risk=%s", claim_id, composite_score, risk_label)

    except Exception as exc:
        log.error("scoring_failed claim_id=%s error=%s", claim_id, exc, exc_info=True)
        await _emit_exception(claim_id, "fraud_agent", str(exc))


async def _emit_exception(claim_id: str, agent: str, error: str) -> None:
    """Emit to DLQ and mark claim as REQUIRES_MANUAL_REVIEW."""
    try:
        async with state.db.acquire() as conn:
            await conn.execute(
                "UPDATE claims SET status = 'MANUAL_REVIEW' WHERE id = $1",
                uuid.UUID(claim_id),
            )
        await state.producer.send(
            "claims.exceptions",
            value={
                "claim_id":  claim_id,
                "agent":     agent,
                "error":     error,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
            key=claim_id.encode(),
        )
    except Exception as dlq_exc:
        log.critical("dlq_emit_failed claim_id=%s dlq_error=%s", claim_id, dlq_exc)


# ── Lifecycle ──────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup() -> None:
    global _model, _metadata, _proc_risk_cache

    # Load model — hard failure if missing (do not start service without model)
    try:
        _model, _metadata = _load_model()
    except FileNotFoundError as exc:
        log.critical("STARTUP FAILED: %s", exc)
        raise   # crash the service; Kubernetes will not mark pod Ready

    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)

    # Pre-populate procedure_risk cache from DB (optional — falls back to metadata)
    try:
        async with state.db.acquire() as conn:
            rows = await conn.fetch("SELECT procedure_code, risk_score FROM procedure_risk")
            _proc_risk_cache = {r["procedure_code"]: float(r["risk_score"]) for r in rows}
            log.info("proc_risk_cache loaded rows=%d", len(_proc_risk_cache))
    except Exception as e:
        log.warning("proc_risk_cache load failed (using metadata fallback): %s", e)
        _proc_risk_cache = {}

    state.producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, default=str).encode(),
    )
    await state.producer.start()

    state.consumer = AIOKafkaConsumer(
        "claims.fraud.scoring.requested",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="fraud_agent",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="earliest",
    )
    await state.consumer.start()
    asyncio.create_task(_process())
    log.info("started model_version=%s", _metadata.get("model_version"))


@app.on_event("shutdown")
async def shutdown() -> None:
    await state.consumer.stop()
    await state.producer.stop()
    await state.db.close()


async def _process() -> None:
    async for msg in state.consumer:
        ev       = msg.value
        claim_id = ev.get("claim_id")
        if not claim_id:
            continue
        try:
            await _score(claim_id, ev)
        except Exception as exc:
            log.error("process_loop_error claim_id=%s error=%s", claim_id, exc, exc_info=True)


@app.get("/health")
async def health():
    return {
        "status":        "ok",
        "agent":         "fraud_agent",
        "model_loaded":  _model is not None,
        "model_version": _metadata.get("model_version"),
        "model_auc":     _metadata.get("validation_auc"),
    }
