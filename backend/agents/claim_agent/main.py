"""
AutonomousClaim — Claim Agent
Orchestrates the full claim lifecycle state machine.
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

import asyncpg
from shared.db.pool import create_pool
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


POSTGRES_URL   = os.getenv("POSTGRES_URL",   "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")


class ClaimStatus(str, Enum):
    SUBMITTED           = "SUBMITTED"
    DOCUMENT_PROCESSING = "DOCUMENT_PROCESSING"
    POLICY_EVALUATION   = "POLICY_EVALUATION"
    FRAUD_SCORING       = "FRAUD_SCORING"
    DECISION            = "DECISION"
    PAYMENT             = "PAYMENT"
    SETTLED             = "SETTLED"
    REJECTED            = "REJECTED"
    MANUAL_REVIEW       = "MANUAL_REVIEW"


class AgentName(str, Enum):
    CLAIM_AGENT    = "claim_agent"
    DOCUMENT_AGENT = "document_agent"
    POLICY_AGENT   = "policy_agent"
    FRAUD_AGENT    = "fraud_agent"
    DECISION_AGENT = "decision_agent"
    PAYMENT_AGENT  = "payment_agent"


@dataclass
class ClaimEvent:
    claim_id:      str
    agent:         str
    status:        str
    explanation:   str
    cited_clauses: list
    timestamp:     str
    metadata:      dict

    def to_dict(self) -> dict:
        return asdict(self)


class AgentState:
    db:       asyncpg.Pool
    producer: AIOKafkaProducer
    consumer: AIOKafkaConsumer


agent_state = AgentState()
app = FastAPI(title="Claim Agent")


@app.on_event("startup")
async def startup():
    agent_state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    agent_state.producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v, default=str).encode(),
    )
    await agent_state.producer.start()

    agent_state.consumer = AIOKafkaConsumer(
        "claims.submitted",
        "claims.document.processed",
        "claims.policy.evaluated",
        "claims.fraud.scored",
        "claims.decision.made",
        "claims.payment.processed",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="claim_agent",
        value_deserializer=lambda m: json.loads(m.decode()),
    )
    await agent_state.consumer.start()
    asyncio.create_task(_process_events())
    print("[claim_agent] started")


@app.on_event("shutdown")
async def shutdown():
    await agent_state.consumer.stop()
    await agent_state.producer.stop()
    await agent_state.db.close()


async def _process_events():
    async for msg in agent_state.consumer:
        event    = msg.value
        topic    = msg.topic
        claim_id = event.get("claim_id")
        if not claim_id:
            continue
        try:
            if   topic == "claims.submitted":          await _on_submitted(claim_id, event)
            elif topic == "claims.document.processed": await _on_document_processed(claim_id, event)
            elif topic == "claims.policy.evaluated":   await _on_policy_evaluated(claim_id, event)
            elif topic == "claims.fraud.scored":       await _on_fraud_scored(claim_id, event)
            elif topic == "claims.decision.made":      await _on_decision_made(claim_id, event)
            elif topic == "claims.payment.processed":  await _on_payment_processed(claim_id, event)
        except Exception as e:
            print(f"[claim_agent] ERROR {topic} {claim_id}: {e}")


async def _transition(
    claim_id:      str,
    new_status:    ClaimStatus,
    agent:         AgentName,
    explanation:   str,
    cited_clauses: Optional[list] = None,
    metadata:      Optional[dict] = None,
) -> ClaimEvent:
    clauses = cited_clauses or []
    meta    = metadata or {}

    async with agent_state.db.acquire() as conn:
        await conn.execute(
            "UPDATE claims SET status = $1, updated_at = NOW() WHERE id = $2",
            new_status.value, uuid.UUID(claim_id),
        )
        # Pass native Python list/dict — asyncpg serialises JSONB correctly.
        # Do NOT pass json.dumps() strings here; that double-encodes them.
        await conn.execute(
            """INSERT INTO claim_events
                 (claim_id, agent, status, explanation, cited_clauses, metadata)
               VALUES ($1, $2, $3, $4, $5, $6)""",
            uuid.UUID(claim_id),
            agent.value,
            new_status.value,
            explanation,
            clauses,   # list  → asyncpg encodes JSONB array automatically
            meta,      # dict  → asyncpg encodes JSONB object automatically
        )

    event = ClaimEvent(
        claim_id=claim_id, agent=agent.value, status=new_status.value,
        explanation=explanation, cited_clauses=clauses,
        timestamp=datetime.utcnow().isoformat(), metadata=meta,
    )
    await agent_state.producer.send(
        "claims.events.all", value=event.to_dict(), key=claim_id.encode(),
    )
    return event


async def _on_submitted(claim_id: str, event: dict):
    await _transition(
        claim_id, ClaimStatus.DOCUMENT_PROCESSING, AgentName.CLAIM_AGENT,
        explanation="Claim received and validated. Routing to Document Agent for OCR processing.",
        metadata={"hospital_id": event.get("hospital_id")},
    )
    await agent_state.producer.send(
        "claims.document.processing.requested",
        value={"claim_id": claim_id, "documents": event.get("documents", []),
               "hospital_id": event.get("hospital_id")},
        key=claim_id.encode(),
    )
    print(f"[claim_agent] submitted→document_processing {claim_id}")


async def _on_document_processed(claim_id: str, event: dict):
    ocr_confidence = event.get("ocr_confidence", 1.0)
    if ocr_confidence < 0.6:
        await _transition(
            claim_id, ClaimStatus.MANUAL_REVIEW, AgentName.CLAIM_AGENT,
            explanation=f"OCR confidence {ocr_confidence:.0%} below threshold. Escalating for manual review.",
        )
        return
    await _transition(
        claim_id, ClaimStatus.POLICY_EVALUATION, AgentName.CLAIM_AGENT,
        explanation=f"Documents verified (OCR confidence: {ocr_confidence:.0%}). Routing to Policy Agent.",
    )
    await agent_state.producer.send(
        "claims.policy.evaluation.requested",
        value={"claim_id": claim_id, "extracted_fields": event.get("extracted_fields", {})},
        key=claim_id.encode(),
    )
    print(f"[claim_agent] document_processed→policy_evaluation {claim_id}")


async def _on_policy_evaluated(claim_id: str, event: dict):
    eligible = event.get("eligible", True)
    if not eligible:
        await _transition(
            claim_id, ClaimStatus.REJECTED, AgentName.CLAIM_AGENT,
            explanation=f"Policy Agent: {event.get('rejection_reason', 'Policy coverage not applicable.')}",
            cited_clauses=event.get("cited_clauses", []),
        )
        return
    await _transition(
        claim_id, ClaimStatus.FRAUD_SCORING, AgentName.CLAIM_AGENT,
        explanation="Policy coverage confirmed. Routing to Fraud Agent for risk scoring.",
        cited_clauses=event.get("cited_clauses", []),
    )
    await agent_state.producer.send(
        "claims.fraud.scoring.requested",
        value={"claim_id": claim_id, "approved_amount": event.get("approved_amount")},
        key=claim_id.encode(),
    )
    print(f"[claim_agent] policy_evaluated→fraud_scoring {claim_id}")


async def _on_fraud_scored(claim_id: str, event: dict):
    fraud_score = event.get("composite_score", 0.0)
    risk_lane   = "high" if fraud_score > 0.7 else "medium" if fraud_score > 0.4 else "low"

    async with agent_state.db.acquire() as conn:
        await conn.execute(
            "UPDATE claims SET risk_lane = $1 WHERE id = $2",
            risk_lane, uuid.UUID(claim_id),
        )

    await _transition(
        claim_id, ClaimStatus.DECISION, AgentName.CLAIM_AGENT,
        explanation=f"Fraud score: {fraud_score:.2f} → Risk lane: {risk_lane.upper()}. Routing to Decision Agent.",
        metadata={"fraud_score": fraud_score, "risk_lane": risk_lane},
    )
    await agent_state.producer.send(
        "claims.decision.requested",
        value={"claim_id": claim_id, "fraud_score": fraud_score, "risk_lane": risk_lane},
        key=claim_id.encode(),
    )
    print(f"[claim_agent] fraud_scored→decision {claim_id}")


async def _on_decision_made(claim_id: str, event: dict):
    decision    = event.get("decision")
    explanation = event.get("explanation", "Decision made by Decision Agent.")

    if decision == "approve":
        await _transition(
            claim_id, ClaimStatus.PAYMENT, AgentName.CLAIM_AGENT,
            explanation=f"Approved. {explanation} Routing to Payment Agent.",
            cited_clauses=event.get("cited_clauses", []),
        )
        await agent_state.producer.send(
            "claims.payment.processing.requested",
            value={"claim_id": claim_id, "amount": event.get("approved_amount")},
            key=claim_id.encode(),
        )
    elif decision == "reject":
        await _transition(
            claim_id, ClaimStatus.REJECTED, AgentName.CLAIM_AGENT,
            explanation=f"Rejected. {explanation}",
            cited_clauses=event.get("cited_clauses", []),
        )
    else:
        await _transition(
            claim_id, ClaimStatus.MANUAL_REVIEW, AgentName.CLAIM_AGENT,
            explanation=f"Escalated for manual review. {explanation}",
        )
    print(f"[claim_agent] decision_made {claim_id} decision={decision}")


async def _on_payment_processed(claim_id: str, event: dict):
    utr = event.get("utr", "MOCK-UTR-000")
    await _transition(
        claim_id, ClaimStatus.SETTLED, AgentName.CLAIM_AGENT,
        explanation=f"Payment of ₹{float(event.get('amount', 0)):,.0f} processed. UTR: {utr}",
        metadata={"utr": utr},
    )
    print(f"[claim_agent] payment_processed→settled {claim_id}")


# ── REST ──────────────────────────────────────────────────────────────────────

class SubmitClaimRequest(BaseModel):
    patient_id:     str
    hospital_id:    str
    amount:         float
    procedure_code: str
    documents:      list[str] = []


@app.post("/claims", status_code=202)
async def submit_claim(req: SubmitClaimRequest):
    claim_id = str(uuid.uuid4())
    async with agent_state.db.acquire() as conn:
        await conn.execute(
            """INSERT INTO claims (id, patient_id, hospital_id, amount, procedure_code, status)
               VALUES ($1, $2, $3, $4, $5, 'SUBMITTED')""",
            uuid.UUID(claim_id), req.patient_id, req.hospital_id,
            req.amount, req.procedure_code,
        )
    await agent_state.producer.send(
        "claims.submitted",
        value={"claim_id": claim_id, "patient_id": req.patient_id,
               "hospital_id": req.hospital_id, "amount": req.amount,
               "procedure_code": req.procedure_code, "documents": req.documents},
        key=claim_id.encode(),
    )
    print(f"[claim_agent] new claim submitted {claim_id}")
    return {"claim_id": claim_id, "status": "SUBMITTED"}


@app.get("/claims/{claim_id}")
async def get_claim(claim_id: str):
    async with agent_state.db.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, patient_id, hospital_id, amount, status,
                      risk_lane, procedure_code, created_at, updated_at
               FROM claims WHERE id = $1""",
            uuid.UUID(claim_id),
        )
    if not row:
        raise HTTPException(404, "Claim not found")
    return dict(row)


@app.get("/claims/{claim_id}/events")
async def get_claim_events(claim_id: str):
    async with agent_state.db.acquire() as conn:
        rows = await conn.fetch(
            """SELECT agent, status, explanation, cited_clauses, metadata, created_at
               FROM claim_events WHERE claim_id = $1 ORDER BY created_at ASC""",
            uuid.UUID(claim_id),
        )
    return [dict(r) for r in rows]


@app.get("/health")
async def health():
    return {"status": "ok", "agent": "claim_agent"}
