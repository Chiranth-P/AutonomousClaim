"""
AutonomousClaim — BFF Admin
- JWT auth (adjudicator / ops_admin roles)
- Full claim queue with fraud scores
- Manual review workflow
- Real-time via Socket.IO
- System analytics
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Optional

import asyncpg
from shared.db.pool import create_pool
import redis.asyncio as aioredis
import socketio
from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
import bcrypt as _bcrypt
from pydantic import BaseModel
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret")
JWT_ALGO = "HS256"
JWT_EXPIRE_MINUTES = 480

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")

def _hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()

def _verify_password(password: str, hashed: str) -> bool:
    return _bcrypt.checkpw(password.encode(), hashed.encode())


class AppState:
    db: asyncpg.Pool
    redis: aioredis.Redis
    kafka_consumer: Optional[AIOKafkaConsumer] = None
    kafka_producer: Optional[AIOKafkaProducer] = None

state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=10)
    state.redis = await aioredis.from_url(REDIS_URL, decode_responses=True)

    # Seed admin user
    async with state.db.acquire() as conn:
        existing = await conn.fetchval("SELECT id FROM users WHERE email = 'admin@demo.com'")
        if not existing:
            await conn.execute(
                "INSERT INTO users (email, password_hash, role) VALUES ($1, $2, 'ops_admin')",
                "admin@demo.com",
                _hash_password("admin123"),
            )

    state.kafka_consumer = AIOKafkaConsumer(
        "claims.events.all",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="bff_admin",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="latest",
    )
    await state.kafka_consumer.start()
    state.kafka_producer = AIOKafkaProducer(
        bootstrap_servers=KAFKA_BOOTSTRAP,
        value_serializer=lambda v: json.dumps(v).encode(),
    )
    await state.kafka_producer.start()
    asyncio.create_task(_kafka_to_socketio())

    yield

    if state.kafka_consumer:
        await state.kafka_consumer.stop()
    if state.kafka_producer:
        await state.kafka_producer.stop()
    await state.db.close()
    await state.redis.aclose()


async def _kafka_to_socketio():
    async for msg in state.kafka_consumer:
        event = msg.value
        claim_id = event.get("claim_id")
        if claim_id:
            await sio.emit(f"claim:{claim_id}:event", event, room=f"claim:{claim_id}")
            await sio.emit("claims:live", event, room="admin:all")


sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*", logger=False)

@sio.event
async def connect(sid, environ, auth):
    token = (auth or {}).get("token")
    if not token:
        raise ConnectionRefusedError("Missing token")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
        await sio.save_session(sid, payload)
        await sio.enter_room(sid, "admin:all")
    except JWTError:
        raise ConnectionRefusedError("Invalid token")

@sio.event
async def subscribe_claim(sid, data):
    claim_id = data.get("claim_id")
    if claim_id:
        await sio.enter_room(sid, f"claim:{claim_id}")

@sio.event
async def disconnect(sid):
    pass


app = FastAPI(title="BFF Admin", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5175", "http://localhost:3001"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer = HTTPBearer()


async def get_admin(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALGO])
        if payload.get("role") not in ("adjudicator", "ops_admin"):
            raise HTTPException(403, "Insufficient role")
        return payload
    except JWTError:
        raise HTTPException(401, "Invalid token")


class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/api/auth/login")
async def login(req: LoginRequest):
    async with state.db.acquire() as conn:
        user = await conn.fetchrow(
            "SELECT id, email, password_hash, role FROM users WHERE email = $1",
            req.email,
        )
    if not user or not _verify_password(req.password, user["password_hash"]):
        raise HTTPException(401, "Invalid credentials")

    expire = datetime.utcnow() + timedelta(minutes=JWT_EXPIRE_MINUTES)
    token = jwt.encode(
        {"sub": str(user["id"]), "email": user["email"], "role": user["role"], "exp": expire},
        JWT_SECRET, algorithm=JWT_ALGO,
    )
    return {"access_token": token, "token_type": "bearer", "role": user["role"]}


@app.post("/api/auth/demo-login")
async def demo_login():
    return await login(LoginRequest(email="admin@demo.com", password="admin123"))


# ── Claims Queue ──────────────────────────────────────────────────────────────

@app.get("/api/claims")
async def list_claims(
    status: Optional[str] = None,
    risk_lane: Optional[str] = None,
    limit: int = 100,
    admin: dict = Depends(get_admin),
):
    filters = []
    params = []
    if status:
        params.append(status)
        filters.append(f"c.status = ${len(params)}")
    if risk_lane:
        params.append(risk_lane)
        filters.append(f"c.risk_lane = ${len(params)}")

    where = f"WHERE {' AND '.join(filters)}" if filters else ""
    params.append(limit)

    async with state.db.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT c.id, c.patient_id, c.hospital_id, c.amount, c.status, c.risk_lane,
                   c.procedure_code, c.created_at,
                   fs.composite_score,
                   pe.eligible, pe.approved_amount
            FROM claims c
            LEFT JOIN LATERAL (
                SELECT composite_score FROM fraud_scores WHERE claim_id = c.id ORDER BY scored_at DESC LIMIT 1
            ) fs ON true
            LEFT JOIN LATERAL (
                SELECT eligible, approved_amount FROM policy_evaluations WHERE claim_id = c.id ORDER BY evaluated_at DESC LIMIT 1
            ) pe ON true
            {where}
            ORDER BY c.created_at DESC LIMIT ${len(params)}
            """,
            *params,
        )
    return [dict(r) for r in rows]


@app.get("/api/claims/{claim_id}")
async def get_claim(claim_id: str, admin: dict = Depends(get_admin)):
    async with state.db.acquire() as conn:
        row = await conn.fetchrow(
            """SELECT id, patient_id, hospital_id, amount, procedure_code,
                      status, risk_lane, created_at, updated_at
               FROM claims WHERE id = $1""",
            uuid.UUID(claim_id),
        )
        events = await conn.fetch(
            """SELECT agent, status, explanation, cited_clauses, metadata, created_at
               FROM claim_events WHERE claim_id = $1 ORDER BY created_at ASC""",
            uuid.UUID(claim_id),
        )
        fraud = await conn.fetchrow(
            """SELECT composite_score, tier_scores, shap_features, duplicate_matches,
                      model_version, scored_at
               FROM fraud_scores WHERE claim_id = $1 ORDER BY scored_at DESC LIMIT 1""",
            uuid.UUID(claim_id),
        )
        policy = await conn.fetchrow(
            """SELECT policy_id, tier_used, eligible, approved_amount,
                      rejection_reason, cited_clauses, confidence
               FROM policy_evaluations WHERE claim_id = $1 ORDER BY evaluated_at DESC LIMIT 1""",
            uuid.UUID(claim_id),
        )
    if not row:
        raise HTTPException(404, "Claim not found")
    return {
        **dict(row),
        "events":            [dict(e) for e in events],
        "fraud_score":       dict(fraud) if fraud else None,
        "policy_evaluation": dict(policy) if policy else None,
    }


class ManualDecisionRequest(BaseModel):
    decision: str  # "approve" | "reject"
    reason: str
    approved_amount: Optional[float] = None


@app.post("/api/claims/{claim_id}/manual-decision")
async def manual_decision(
    claim_id: str,
    req: ManualDecisionRequest,
    admin: dict = Depends(get_admin),
):
    """Adjudicator manually approves or rejects a claim in MANUAL_REVIEW."""
    if req.decision not in ("approve", "reject"):
        raise HTTPException(400, "decision must be 'approve' or 'reject'")

    async with state.db.acquire() as conn:
        claim = await conn.fetchrow("SELECT amount FROM claims WHERE id = $1", uuid.UUID(claim_id))
        if not claim:
            raise HTTPException(404)

    # Emit to decision topic as if decision agent decided
    await state.kafka_producer.send(
        "claims.decision.made",
        value={
            "claim_id": claim_id,
            "decision": req.decision,
            "explanation": f"Manual adjudication by {admin.get('email', 'admin')}: {req.reason}",
            "approved_amount": req.approved_amount or float(claim["amount"]),
            "cited_clauses": [],
            "timestamp": datetime.utcnow().isoformat(),
        },
        key=claim_id.encode(),
    )
    return {"status": "decision_submitted", "decision": req.decision}


# ── Analytics ─────────────────────────────────────────────────────────────────

@app.get("/api/analytics/overview")
async def analytics_overview(admin: dict = Depends(get_admin)):
    async with state.db.acquire() as conn:
        total = await conn.fetchval("SELECT COUNT(*) FROM claims")
        by_status = await conn.fetch("SELECT status, COUNT(*) as count, SUM(amount) as total FROM claims GROUP BY status")
        by_risk = await conn.fetch("SELECT risk_lane, COUNT(*) as count FROM claims WHERE risk_lane IS NOT NULL GROUP BY risk_lane")
        recent_fraud = await conn.fetch(
            "SELECT claim_id, composite_score, scored_at FROM fraud_scores ORDER BY scored_at DESC LIMIT 10"
        )
        avg_amount = await conn.fetchval("SELECT AVG(amount) FROM claims")
    return {
        "total_claims": total,
        "avg_amount": float(avg_amount or 0),
        "by_status": [dict(r) for r in by_status],
        "by_risk_lane": [dict(r) for r in by_risk],
        "recent_fraud_scores": [dict(r) for r in recent_fraud],
    }


@app.get("/api/claims/{claim_id}/trace")
async def get_decision_trace(claim_id: str, admin: dict = Depends(get_admin)):
    """Full decision lineage trace — inputs, outputs, latency per agent."""
    import httpx
    state_tracker = os.getenv("STATE_TRACKER_URL", "http://state-tracker:8200")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{state_tracker}/claims/{claim_id}/trace")
            return r.json()
    except Exception:
        # Direct DB fallback
        async with state.db.acquire() as conn:
            rows = await conn.fetch(
                """SELECT agent, stage, inputs, outputs, latency_ms, decision, confidence, created_at
                   FROM decision_traces WHERE claim_id = $1 ORDER BY created_at ASC""",
                claim_id,
            )
        return [dict(r) for r in rows]


@app.get("/api/metrics")
async def get_metrics(admin: dict = Depends(get_admin)):
    """Real-time AI system metrics from observability layer."""
    import httpx
    state_tracker = os.getenv("STATE_TRACKER_URL", "http://state-tracker:8200")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"{state_tracker}/metrics")
            return r.json()
    except Exception as e:
        return {"error": str(e)}


@app.get("/api/admin/audit-reports")
async def list_audit_reports(
    admin:  dict = Depends(get_admin),
    limit:  int = 50,
    status: str = "",
):
    """List all claim audit reports for admin review."""
    async with state.db.acquire() as conn:
        query = """
            SELECT
                c.id, c.patient_id, c.hospital_id, c.amount, c.procedure_code, c.status as claim_status,
                ar.compliance_score, ar.total_billed, ar.total_approved, ar.total_excess,
                ar.audit_decision, ar.created_at as audited_at,
                d.status as dispute_status
            FROM claims c
            LEFT JOIN claim_audit_reports ar ON ar.claim_id = c.id::text
            LEFT JOIN LATERAL (
                SELECT status FROM disputes WHERE claim_id = c.id::text
                ORDER BY created_at DESC LIMIT 1
            ) d ON true
            WHERE ar.audit_decision IS NOT NULL
        """
        if status:
            query += f" AND ar.audit_decision = '{status}'"
        query += " ORDER BY ar.created_at DESC LIMIT $1"
        rows = await conn.fetch(query, limit)
    return [dict(r) for r in rows]


@app.get("/api/admin/disputes")
async def list_disputes(
    admin:  dict = Depends(get_admin),
    status: str = "",
):
    """List all disputes for admin review."""
    async with state.db.acquire() as conn:
        query = "SELECT * FROM disputes"
        if status:
            query += f" WHERE status = '{status}'"
        query += " ORDER BY created_at DESC LIMIT 100"
        rows = await conn.fetch(query)
    return [dict(r) for r in rows]


@app.get("/api/admin/claims/{claim_id}/audit")
async def get_claim_audit(claim_id: str, admin: dict = Depends(get_admin)):
    """Get full audit report for a specific claim."""
    async with state.db.acquire() as conn:
        audit = await conn.fetchrow(
            "SELECT * FROM claim_audit_reports WHERE claim_id = $1", claim_id)
        dispute = await conn.fetchrow(
            "SELECT * FROM disputes WHERE claim_id = $1 ORDER BY created_at DESC LIMIT 1", claim_id)
        report_cache = await conn.fetchrow(
            "SELECT report_text FROM audit_reports_cache WHERE claim_id = $1", claim_id)
    if not audit:
        raise HTTPException(status_code=404, detail="No audit report found for this claim.")
    return {
        "audit":        dict(audit),
        "dispute":      dict(dispute) if dispute else None,
        "report_text":  report_cache["report_text"] if report_cache else None,
    }


@app.post("/api/admin/disputes/{dispute_id}/resolve")
async def resolve_dispute(
    dispute_id: int,
    body:       dict = Body(...),
    admin:      dict = Depends(get_admin),
):
    """Resolve or reject a dispute."""
    resolution = body.get("resolution", "resolved")  # resolved | rejected
    note       = body.get("note", "")

    async with state.db.acquire() as conn:
        await conn.execute(
            """UPDATE disputes SET status = $1, admin_note = $2, updated_at = NOW()
               WHERE id = $3""",
            resolution, note, dispute_id,
        )
    return {"status": resolution, "dispute_id": dispute_id}


@app.post("/api/admin/disputes/{dispute_id}/escalate")
async def escalate_dispute(
    dispute_id: int,
    body:       dict = Body(...),
    admin:      dict = Depends(get_admin),
):
    """Escalate dispute to IRDAI or senior review."""
    note = body.get("note", "Escalated to senior review.")
    async with state.db.acquire() as conn:
        await conn.execute(
            "UPDATE disputes SET status = 'escalated', admin_note = $1, updated_at = NOW() WHERE id = $2",
            note, dispute_id,
        )
    return {"status": "escalated", "dispute_id": dispute_id}


@app.get("/api/admin/audit-summary")
async def get_audit_summary(admin: dict = Depends(get_admin)):
    """Quick insights: today stats for admin dashboard."""
    from datetime import date
    async with state.db.acquire() as conn:
        row = await conn.fetchrow("""
            SELECT
                COUNT(*)::int                              AS total_processed,
                COALESCE(AVG(compliance_score), 0)        AS avg_compliance,
                COALESCE(SUM(total_excess), 0)            AS total_excess,
                COUNT(*) FILTER (WHERE audit_decision = 'FRAUD_SUSPECTED')::int AS fraud_count
            FROM claim_audit_reports
            WHERE created_at::date = CURRENT_DATE
        """)
    return {
        "total_processed": row["total_processed"] or 0,
        "avg_compliance":  float(row["avg_compliance"] or 0),
        "total_excess":    float(row["total_excess"] or 0),
        "fraud_count":     row["fraud_count"] or 0,
    }


@app.get("/health")
async def health():
    return {"status": "ok", "bff": "admin"}


socket_app = socketio.ASGIApp(sio, app)
