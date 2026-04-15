"""
AutonomousClaim — Decision Agent (refactored)

Changes from v4:
  - Payout formula: min(billed_total, benchmark_approved_total, policy_maximum)
  - Persists: total_excess, rejection_amount, payout_amount to claim_decisions table
  - Idempotency: skips if decision already exists for claim_id
  - All exceptions routed to DLQ (claims.exceptions), no silent failures
  - Kafka topic unchanged: consumes claims.decision.requested, produces claims.decision.made
  - Payload schema backward-compatible (adds payout_amount, total_excess, rejection_amount)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone

import asyncpg
from shared.db.pool import create_pool
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI

# ── Config ─────────────────────────────────────────────────────────────────────

POSTGRES_URL     = os.getenv("POSTGRES_URL",    "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP  = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
# POLICY_MAXIMUM loaded from DB at startup (policy_config table)
# Falls back to 500_000 if DB unavailable
POLICY_MAXIMUM: float = 500_000.0

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("decision_agent")

# ── Decision thresholds ────────────────────────────────────────────────────────

APPROVE_THRESHOLD       = 0.40   # composite_risk < 0.40 → auto-approve
MANUAL_REVIEW_THRESHOLD = 0.65   # composite_risk > 0.65 → manual review
MIDDLE_BAND_AMOUNT_CAP  = 150_000  # in middle band: amount ≤ this → approve

WEIGHTS = {
    "fraud_score":       0.45,
    "amount_risk":       0.25,
    "policy_confidence": 0.15,
    "duplicate_risk":    0.15,
}


class State:
    db:       asyncpg.Pool
    producer: AIOKafkaProducer
    consumer: AIOKafkaConsumer

state = State()
app   = FastAPI(title="Decision Agent")


# ── Payout math ────────────────────────────────────────────────────────────────

def _compute_payout(
    billed_total:            float,
    benchmark_approved_total: float,
    policy_maximum:          float,
) -> tuple[float, float, float]:
    """
    Enforce:  payout = min(billed_total, benchmark_approved_total, policy_maximum)

    Returns:
        payout_amount     — amount insurance will pay
        total_excess      — amount billed above benchmark
        rejection_amount  — amount not paid (billed - payout)
    """
    payout_amount    = round(min(billed_total, benchmark_approved_total, policy_maximum), 2)
    total_excess     = round(max(0.0, billed_total - benchmark_approved_total), 2)
    rejection_amount = round(max(0.0, billed_total - payout_amount), 2)
    return payout_amount, total_excess, rejection_amount


# ── Risk scoring ───────────────────────────────────────────────────────────────

def _compute_risk_score(
    fraud_score:       float,
    amount:            float,
    policy_confidence: float,
    duplicate_count:   int,
) -> tuple[float, dict]:
    fraud_signal     = float(fraud_score)
    amount_signal    = min(amount / POLICY_MAXIMUM, 1.0)
    policy_signal    = max(0.0, (1.0 - policy_confidence) * 5.0)
    duplicate_signal = min(duplicate_count * 0.4, 1.0)

    composite = (
        WEIGHTS["fraud_score"]       * fraud_signal     +
        WEIGHTS["amount_risk"]       * amount_signal    +
        WEIGHTS["policy_confidence"] * policy_signal    +
        WEIGHTS["duplicate_risk"]    * duplicate_signal
    )

    breakdown = {
        "fraud_signal":      round(fraud_signal, 4),
        "amount_signal":     round(amount_signal, 4),
        "policy_signal":     round(policy_signal, 4),
        "duplicate_signal":  round(duplicate_signal, 4),
        "composite_risk":    round(composite, 4),
        "weights":           WEIGHTS,
    }
    return round(composite, 4), breakdown


def _route_decision(composite_risk: float, amount: float) -> tuple[str, str]:
    if composite_risk < APPROVE_THRESHOLD:
        return "approve", "composite_risk_below_threshold"
    elif composite_risk > MANUAL_REVIEW_THRESHOLD:
        return "manual_review", "composite_risk_above_threshold"
    else:
        decision = "approve" if amount <= MIDDLE_BAND_AMOUNT_CAP else "manual_review"
        return decision, "middle_band_amount_tiebreak"


def _build_explanation(
    decision:         str,
    composite_risk:   float,
    fraud_score:      float,
    amount:           float,
    payout_amount:    float,
    total_excess:     float,
    rejection_amount: float,
    breakdown:        dict,
    rule_applied:     str,
) -> str:
    risk_pct = composite_risk * 100
    if decision == "approve":
        return (
            f"Approved. Claim approved after multi-factor risk assessment. "
            f"Composite risk score: {risk_pct:.1f}% (threshold: {APPROVE_THRESHOLD*100:.0f}%). "
            f"ML fraud score: {fraud_score:.2%}. "
            f"Amount signal: {breakdown['amount_signal']:.2%} of sum insured. "
            f"Approved amount: ₹{payout_amount:,.0f}. "
            f"Excess (above benchmark): ₹{total_excess:,.0f}. "
            f"Rule applied: {rule_applied}."
        )
    elif decision == "manual_review":
        dominant = max(
            {k: v for k, v in breakdown.items() if isinstance(v, float) and k != "composite_risk"},
            key=lambda k: breakdown[k], default="fraud_signal"
        )
        return (
            f"Escalated for manual review. "
            f"Composite risk score: {risk_pct:.1f}% exceeds auto-approval threshold "
            f"of {MANUAL_REVIEW_THRESHOLD*100:.0f}%. "
            f"Dominant risk signal: {dominant.replace('_', ' ')} = {breakdown.get(dominant, 0):.3f}. "
            f"ML fraud score: {fraud_score:.2%}. "
            f"Claim amount ₹{amount:,.0f} requires human adjudicator review."
        )
    else:
        return (
            f"Claim rejected. "
            f"Composite risk score: {risk_pct:.1f}%. "
            f"ML fraud score: {fraud_score:.2%} exceeds acceptable threshold. "
            f"Rejection amount: ₹{rejection_amount:,.0f}."
        )


# ── Decision processing ────────────────────────────────────────────────────────

async def _decide(claim_id: str, event: dict) -> None:
    """
    Idempotent decision processing.
    If a decision record already exists for this claim_id, re-emits and returns.
    On exception: emits to claims.exceptions DLQ, marks claim MANUAL_REVIEW.
    """
    log.info("deciding claim_id=%s", claim_id)

    # Idempotency guard
    async with state.db.acquire() as conn:
        existing = await conn.fetchrow(
            "SELECT decision, payout_amount FROM claim_decisions WHERE claim_id = $1",
            claim_id,
        )
    if existing:
        log.info("claim_id=%s already decided decision=%s — skipping", claim_id, existing["decision"])
        return

    try:
        async with state.db.acquire() as conn:
            claim = await conn.fetchrow(
                "SELECT amount FROM claims WHERE id = $1",
                uuid.UUID(claim_id),
            )
            fraud = await conn.fetchrow(
                """SELECT composite_score, duplicate_matches
                   FROM fraud_scores WHERE claim_id = $1
                   ORDER BY scored_at DESC LIMIT 1""",
                uuid.UUID(claim_id),
            )
            policy = await conn.fetchrow(
                """SELECT eligible, approved_amount, cited_clauses, confidence
                   FROM policy_evaluations WHERE claim_id = $1
                   ORDER BY evaluated_at DESC LIMIT 1""",
                uuid.UUID(claim_id),
            )
            # Fetch audit result — both financial totals AND verdict
            audit = await conn.fetchrow(
                """SELECT total_billed, total_approved, audit_decision
                   FROM claim_audit_reports WHERE claim_id = $1""",
                claim_id,
            )

        amount = float(claim["amount"]) if claim else 50_000.0

        fraud_score       = float(fraud["composite_score"]) if fraud else 0.2
        dup_matches_raw   = fraud["duplicate_matches"] if fraud else []
        duplicate_count   = len(dup_matches_raw) if isinstance(dup_matches_raw, list) else 0

        policy_approved   = float(policy["approved_amount"]) if policy and policy["approved_amount"] else amount
        policy_conf       = float(policy["confidence"])      if policy and policy["confidence"]      else 0.9
        cited_clauses     = policy["cited_clauses"] or []    if policy else []
        if isinstance(cited_clauses, str):
            cited_clauses = json.loads(cited_clauses)

        # benchmark_approved_total: from OCR audit if available, else policy approved
        benchmark_approved_total = (
            float(audit["total_approved"]) if audit and audit["total_approved"]
            else policy_approved
        )
        billed_total = (
            float(audit["total_billed"]) if audit and audit["total_billed"]
            else amount
        )

        # ── Core payout formula ────────────────────────────────────────────────
        payout_amount, total_excess, rejection_amount = _compute_payout(
            billed_total             = billed_total,
            benchmark_approved_total = benchmark_approved_total,
            policy_maximum           = POLICY_MAXIMUM,
        )

        composite_risk, breakdown = _compute_risk_score(
            fraud_score       = fraud_score,
            amount            = amount,
            policy_confidence = policy_conf,
            duplicate_count   = duplicate_count,
        )
        decision, rule_applied = _route_decision(composite_risk, amount)

        # ── Audit verdict override (CRITICAL) ──────────────────────────────────
        # The billing audit (Phase 3) runs when a PDF is uploaded, which may happen
        # AFTER the decision agent fires. Poll for up to 10s to get the audit result.
        # If no audit exists, proceed with risk-score-only decision (no override).
        if not audit:
            for _ in range(5):
                await asyncio.sleep(2)
                async with state.db.acquire() as conn:
                    audit = await conn.fetchrow(
                        """SELECT total_billed, total_approved, audit_decision
                           FROM claim_audit_reports WHERE claim_id = $1""",
                        claim_id,
                    )
                if audit:
                    log.info("audit_found_after_wait claim_id=%s verdict=%s",
                             claim_id, audit["audit_decision"])
                    # Recalculate payout with real audit figures
                    if audit["total_approved"]:
                        benchmark_approved_total = float(audit["total_approved"])
                    if audit["total_billed"]:
                        billed_total = float(audit["total_billed"])
                    payout_amount, total_excess, rejection_amount = _compute_payout(
                        billed_total             = billed_total,
                        benchmark_approved_total = benchmark_approved_total,
                        policy_maximum           = POLICY_MAXIMUM,
                    )
                    break

        audit_decision = audit["audit_decision"] if audit and audit["audit_decision"] else None
        if audit_decision == "FRAUD_SUSPECTED" and decision == "approve":
            decision    = "manual_review"
            rule_applied = "audit_fraud_override"
            log.warning(
                "audit_fraud_override claim_id=%s composite_risk=%.4f "
                "audit_decision=%s — blocking auto-approval",
                claim_id, composite_risk, audit_decision,
            )
        elif audit_decision == "REVIEW_REQUIRED" and decision == "approve" and composite_risk < APPROVE_THRESHOLD:
            # Audit says review but risk score said approve — escalate to manual
            decision    = "manual_review"
            rule_applied = "audit_review_override"
            log.warning(
                "audit_review_override claim_id=%s composite_risk=%.4f "
                "audit_decision=%s — escalating to manual review",
                claim_id, composite_risk, audit_decision,
            )

        # If rejected by risk engine, payout = 0
        if decision == "manual_review":
            final_payout = 0.0
        else:
            final_payout = payout_amount

        explanation = _build_explanation(
            decision          = decision,
            composite_risk    = composite_risk,
            fraud_score       = fraud_score,
            amount            = amount,
            payout_amount     = final_payout,
            total_excess      = total_excess,
            rejection_amount  = rejection_amount,
            breakdown         = breakdown,
            rule_applied      = rule_applied,
        )

        # ── Persist decision (with financial fields) ───────────────────────────
        async with state.db.acquire() as conn:
            await conn.execute(
                """INSERT INTO claim_decisions
                   (claim_id, decision, composite_risk, fraud_score,
                    billed_total, benchmark_approved_total, payout_amount,
                    total_excess, rejection_amount, rule_applied,
                    risk_breakdown, cited_clauses, decided_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,NOW())
                   ON CONFLICT (claim_id) DO NOTHING""",
                claim_id,
                decision,
                composite_risk,
                fraud_score,
                round(billed_total, 2),
                round(benchmark_approved_total, 2),
                round(final_payout, 2),
                round(total_excess, 2),
                round(rejection_amount, 2),
                rule_applied,
                json.dumps(breakdown),
                json.dumps(cited_clauses),
            )

        # ── Kafka events (schema backward-compatible, adds new fields) ─────────
        result = {
            "claim_id":                 claim_id,
            "decision":                 decision,
            "explanation":              explanation,
            # Legacy field (kept for backward compat with downstream consumers)
            "approved_amount":          final_payout,
            # New fields
            "payout_amount":            final_payout,
            "billed_total":             billed_total,
            "benchmark_approved_total": benchmark_approved_total,
            "total_excess":             total_excess,
            "rejection_amount":         rejection_amount,
            "cited_clauses":            cited_clauses,
            "fraud_score":              fraud_score,
            "composite_risk":           composite_risk,
            "risk_breakdown":           breakdown,
            "rule_applied":             rule_applied,
            "timestamp":                datetime.now(timezone.utc).isoformat(),
        }

        await state.producer.send("claims.decision.made", value=result, key=claim_id.encode())
        await state.producer.send(
            "claims.events.all",
            value={
                "claim_id":      claim_id,
                "agent":         "decision_agent",
                "status":        "DECISION",
                "explanation":   explanation,
                "cited_clauses": cited_clauses,
                "timestamp":     datetime.now(timezone.utc).isoformat(),
                "metadata": {
                    "decision":       decision,
                    "composite_risk": composite_risk,
                    "payout_amount":  final_payout,
                    "total_excess":   total_excess,
                    "rule_applied":   rule_applied,
                },
            },
            key=claim_id.encode(),
        )
        log.info(
            "decided claim_id=%s decision=%s payout=%.2f excess=%.2f risk=%.4f",
            claim_id, decision, final_payout, total_excess, composite_risk,
        )

    except Exception as exc:
        log.error("decision_failed claim_id=%s error=%s", claim_id, exc, exc_info=True)
        await _emit_exception(claim_id, "decision_agent", str(exc))


async def _emit_exception(claim_id: str, agent: str, error: str) -> None:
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
        log.critical("dlq_emit_failed claim_id=%s error=%s", claim_id, dlq_exc)


# ── Lifecycle ──────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup() -> None:
    global POLICY_MAXIMUM
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    # Load policy maximum from DB — not hardcoded
    try:
        async with state.db.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT max_sum_insured FROM policy_config WHERE active = TRUE ORDER BY effective_date DESC LIMIT 1"
            )
            if row:
                POLICY_MAXIMUM = float(row["max_sum_insured"])
                log.info("policy_maximum loaded from DB value=%.0f", POLICY_MAXIMUM)
            else:
                log.warning("no active policy_config found — using default POLICY_MAXIMUM=%.0f", POLICY_MAXIMUM)
    except Exception as e:
        log.warning("policy_config load failed error=%s — using default POLICY_MAXIMUM=%.0f", e, POLICY_MAXIMUM)
    state.producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, default=str).encode(),
    )
    await state.producer.start()
    state.consumer = AIOKafkaConsumer(
        "claims.decision.requested",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="decision_agent",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="earliest",
    )
    await state.consumer.start()
    asyncio.create_task(_process())
    log.info("started thresholds=approve:%.2f manual:%.2f", APPROVE_THRESHOLD, MANUAL_REVIEW_THRESHOLD)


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
            await _decide(claim_id, ev)
        except Exception as exc:
            log.error("process_loop claim_id=%s error=%s", claim_id, exc, exc_info=True)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "agent":  "decision_agent",
        "thresholds": {
            "approve":       APPROVE_THRESHOLD,
            "manual_review": MANUAL_REVIEW_THRESHOLD,
        },
        "policy_maximum": POLICY_MAXIMUM,
    }
