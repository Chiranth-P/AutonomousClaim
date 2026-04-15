"""
AutonomousClaim — BFF Hospital
- JWT auth (email/password)
- Submit claims → Claim Agent
- Real-time claim tracking via Socket.IO
- Document upload
- Analytics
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
import httpx
import redis.asyncio as aioredis
import socketio
from fastapi import Depends, FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
import bcrypt as _bcrypt
from pydantic import BaseModel
from aiokafka import AIOKafkaConsumer

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret")
JWT_ALGO = "HS256"
JWT_EXPIRE_MINUTES = 480  # 8 hours for hospital staff

POSTGRES_URL = os.getenv("POSTGRES_URL", "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
CLAIM_AGENT_URL = os.getenv("CLAIM_AGENT_URL", "http://claim-agent:8100")
STATE_TRACKER_URL = os.getenv("STATE_TRACKER_URL", "http://state-tracker:8200")

def _hash_password(password: str) -> str:
    return _bcrypt.hashpw(password.encode(), _bcrypt.gensalt()).decode()

def _verify_password(password: str, hashed: str) -> bool:
    return _bcrypt.checkpw(password.encode(), hashed.encode())


class AppState:
    db: asyncpg.Pool
    redis: aioredis.Redis
    kafka_consumer: Optional[AIOKafkaConsumer] = None
    kafka_producer: Optional[object] = None
    minio: Optional[object] = None

state = AppState()


def _init_minio():
    try:
        from minio import Minio
        endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000").replace("http://", "").replace("https://", "")
        client   = Minio(endpoint,
                         access_key=os.getenv("MINIO_ACCESS_KEY", "admin"),
                         secret_key=os.getenv("MINIO_SECRET_KEY", "password123"),
                         secure=False)
        if not client.bucket_exists("claim-documents"):
            client.make_bucket("claim-documents")
        return client
    except Exception as e:
        print(f"[hospital_bff] MinIO init warning: {e}")
        return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=10)
    state.redis = await aioredis.from_url(REDIS_URL, decode_responses=True)
    state.minio = _init_minio()

    # Start persistent Kafka producer
    try:
        from aiokafka import AIOKafkaProducer
        import json as _json
        state.kafka_producer = AIOKafkaProducer(
            bootstrap_servers=KAFKA_BOOTSTRAP,
            value_serializer=lambda v: _json.dumps(v, default=str).encode(),
        )
        await state.kafka_producer.start()
    except Exception as e:
        print(f"[hospital_bff] Kafka producer warning: {e}")
        state.kafka_producer = None

    # Seed demo hospital user if not exists
    async with state.db.acquire() as conn:
        existing = await conn.fetchval("SELECT id FROM users WHERE email = 'hospital@demo.com'")
        if not existing:
            await conn.execute(
                "INSERT INTO users (email, password_hash, role, hospital_id) VALUES ($1, $2, 'hospital_staff', 'HOSP-001')",
                "hospital@demo.com",
                _hash_password("demo123"),
            )

    state.kafka_consumer = AIOKafkaConsumer(
        "claims.events.all",
        bootstrap_servers=KAFKA_BOOTSTRAP,
        group_id="bff_hospital",
        value_deserializer=lambda m: json.loads(m.decode()),
        auto_offset_reset="latest",
    )
    await state.kafka_consumer.start()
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
            await sio.emit("claims:update", event, room="hospital:all")


sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*", logger=False)

@sio.event
async def connect(sid, environ, auth):
    token = (auth or {}).get("token")
    if not token:
        raise ConnectionRefusedError("Missing token")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
        hospital_id = payload.get("hospital_id", "HOSP-001")
        await sio.save_session(sid, {"hospital_id": hospital_id, "user_id": payload["sub"]})
        await sio.enter_room(sid, "hospital:all")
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


app = FastAPI(title="BFF Hospital", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5174", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer = HTTPBearer()


async def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        payload = jwt.decode(creds.credentials, JWT_SECRET, algorithms=[JWT_ALGO])
        return payload
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")


# ── Auth ──────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str


@app.post("/api/auth/login")
async def login(req: LoginRequest):
    async with state.db.acquire() as conn:
        user = await conn.fetchrow(
            "SELECT id, email, password_hash, role, hospital_id FROM users WHERE email = $1",
            req.email,
        )
    if not user or not _verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    expire = datetime.utcnow() + timedelta(minutes=JWT_EXPIRE_MINUTES)
    token = jwt.encode(
        {
            "sub": str(user["id"]),
            "email": user["email"],
            "role": user["role"],
            "hospital_id": user["hospital_id"],
            "exp": expire,
        },
        JWT_SECRET,
        algorithm=JWT_ALGO,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"email": user["email"], "role": user["role"], "hospital_id": user["hospital_id"]},
    }


@app.post("/api/auth/demo-login")
async def demo_login():
    """One-click demo login for presentations."""
    req = LoginRequest(email="hospital@demo.com", password="demo123")
    return await login(req)


# ── Claims ────────────────────────────────────────────────────────────────────

class SubmitClaimRequest(BaseModel):
    patient_id: str
    amount: float
    procedure_code: str
    documents: list[str] = []


@app.post("/api/claims", status_code=202)
async def submit_claim(req: SubmitClaimRequest, user: dict = Depends(get_current_user)):
    hospital_id = user.get("hospital_id", "HOSP-001")
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{CLAIM_AGENT_URL}/claims",
            json={
                "patient_id": req.patient_id,
                "hospital_id": hospital_id,
                "amount": req.amount,
                "procedure_code": req.procedure_code,
                "documents": req.documents,
            },
            timeout=10.0,
        )
        resp.raise_for_status()
    result = resp.json()

    # Run benchmark comparison immediately at submission time using claim amount.
    # This ensures claims without PDF uploads still get audited against benchmarks.
    # When a PDF is later uploaded, ON CONFLICT DO UPDATE overwrites this initial audit.
    claim_id = result.get("claim_id") or result.get("id")
    if claim_id:
        asyncio.create_task(_run_submission_benchmark(
            claim_id       = str(claim_id),
            procedure_code = req.procedure_code,
            hospital_id    = hospital_id,
            claim_amount   = float(req.amount),
        ))

    return result


async def _run_submission_benchmark(
    claim_id: str,
    procedure_code: str,
    hospital_id: str,
    claim_amount: float,
) -> None:
    """
    Run benchmark comparison at claim submission time (no PDF).
    Uses procedure_code + claim_amount as the only inputs.
    Produces REQUIRES_MANUAL_REVIEW if no itemized amounts can be extracted.
    Runs as a background task — does not block the HTTP response.
    """
    await asyncio.sleep(1.5)   # wait for claim to be persisted by claim_agent
    try:
        from shared.benchmark_engine import run_benchmark_comparison
        async with state.db.acquire() as conn:
            # Check if claim is already in MANUAL_REVIEW (mismatch hard stop from upload)
            claim_status = await conn.fetchval(
                "SELECT status FROM claims WHERE id = $1", uuid.UUID(claim_id)
            )
            if claim_status == "MANUAL_REVIEW":
                print(f"[submit] claim {claim_id} is MANUAL_REVIEW — skipping submission benchmark")
                return

            # Check if audit already exists (uploaded PDF may have run first)
            existing = await conn.fetchrow(
                "SELECT claim_id FROM claim_audit_reports WHERE claim_id = $1",
                claim_id,
            )
            if existing:
                print(f"[submit] audit already exists for {claim_id} — skipping submission benchmark")
                return

            fraud_row = await conn.fetchrow(
                "SELECT composite_score FROM fraud_scores WHERE claim_id = $1 ORDER BY scored_at DESC LIMIT 1",
                uuid.UUID(claim_id),
            )
            fraud_score = float(fraud_row["composite_score"]) if fraud_row else 0.0

            # Build minimal extracted dict using only procedure code and claim amount
            # No itemized amounts — benchmark engine will route to REQUIRES_MANUAL_REVIEW
            # unless the procedure code maps cleanly to a known benchmark
            extracted = {
                "total_amount": claim_amount,
                "procedure":    "",   # no OCR — procedure resolved from code_map in engine
            }

            print(f"[submit] running submission benchmark claim_id={claim_id} "
                  f"proc={procedure_code} amount={claim_amount}")

            await run_benchmark_comparison(
                conn           = conn,
                claim_id       = claim_id,
                procedure_code = procedure_code,
                hospital_id    = hospital_id,
                extracted      = extracted,
                fraud_score    = fraud_score,
                claim_amount   = claim_amount,
            )
    except Exception as e:
        print(f"[submit] submission benchmark error claim_id={claim_id}: {e}")


@app.get("/api/claims")
async def list_claims(limit: int = 50, user: dict = Depends(get_current_user)):
    hospital_id = user.get("hospital_id", "HOSP-001")
    cached = await state.redis.get(f"hospital:claims:{hospital_id}")
    if cached:
        return json.loads(cached)

    async with state.db.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, patient_id, amount, status, risk_lane, created_at
            FROM claims WHERE hospital_id = $1
            ORDER BY created_at DESC LIMIT $2
            """,
            hospital_id, limit,
        )
    result = [dict(r) for r in rows]
    await state.redis.setex(f"hospital:claims:{hospital_id}", 30, json.dumps(result, default=str))
    return result


@app.get("/api/claims/{claim_id}")
async def get_claim(claim_id: str, user: dict = Depends(get_current_user)):
    async with state.db.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, patient_id, hospital_id, amount, status, risk_lane, procedure_code, created_at FROM claims WHERE id = $1",
            uuid.UUID(claim_id),
        )
        events = await conn.fetch(
            "SELECT agent, status, explanation, cited_clauses, metadata, created_at FROM claim_events WHERE claim_id = $1 ORDER BY created_at ASC",
            uuid.UUID(claim_id),
        )
    if not row:
        raise HTTPException(404, "Claim not found")
    return {**dict(row), "events": [dict(e) for e in events]}


@app.post("/api/claims/upload")
async def upload_and_ocr(
    file:       UploadFile = File(...),
    claim_id:   Optional[str] = None,
    doc_label:  Optional[str] = None,   # "bill" | "discharge" | "prescription" | "aadhaar"
    user: dict = Depends(get_current_user),
):
    """
    Phase 1.5: Upload document → MinIO → Tesseract OCR → Kafka event.
    Returns structured confidence breakdown + classified document type.
    """
    import io as _io
    from shared.ocr_service import extract_text_from_bytes

    # Validate file size
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="File too large. Maximum size is 10MB.")
    if len(content) < 100:
        raise HTTPException(status_code=422, detail="File appears empty or corrupt.")

    mime_type = file.content_type or "application/octet-stream"
    doc_id    = str(uuid.uuid4())
    cid       = claim_id or "unassigned"
    minio_key = f"documents/{cid}/{doc_id}/{file.filename}"
    label     = doc_label or file.filename or "unknown"

    # 1. Upload to MinIO
    minio_ok = False
    try:
        if state.minio:
            state.minio.put_object(
                "claim-documents", minio_key,
                _io.BytesIO(content), length=len(content),
                content_type=mime_type,
            )
            minio_ok = True
    except Exception as e:
        print(f"[upload] MinIO warning: {e}")

    print(f"[upload] Uploading document for claim_id: {claim_id}, file: {file.filename}")
    # 2. Run OCR with full pipeline
    ocr = extract_text_from_bytes(content, mime_type, label)

    if not ocr["success"]:
        raise HTTPException(status_code=422, detail=f"OCR failed: {ocr.get('error','unknown error')}")

    overall_conf = ocr["confidence"]["overall"]
    doc_type     = ocr["document_type"]

    # 3. Persist document metadata to DB
    if claim_id:
        try:
            async with state.db.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO documents
                      (id, claim_id, minio_key, original_name, mime_type,
                       size_bytes, ocr_status, ocr_confidence, extracted_fields)
                    VALUES ($1,$2,$3,$4,$5,$6,'complete',$7,$8)
                    ON CONFLICT DO NOTHING
                    """,
                    uuid.UUID(doc_id), uuid.UUID(claim_id),
                    minio_key, file.filename, mime_type, len(content),
                    overall_conf,
                    json.dumps({
                        "document_type":  doc_type,
                        "page_count":     ocr["page_count"],
                        "raw_text_preview": ocr["raw_text"][:500],
                        "raw_text":       ocr["raw_text"],
                        "confidence":     ocr["confidence"],
                        "minio_key":      minio_key,
                    }),
                )
        except Exception as e:
            print(f"[upload] DB persist warning: {e}")

    # 4. Phase 2 — LLM structured extraction
    extraction = None
    try:
        from shared.extraction_service import extract_structured
        extraction = await extract_structured(
            claim_id       = claim_id or doc_id,
            doc_type       = doc_type,
            raw_text       = ocr["raw_text"],
            cleaned_text   = ocr.get("cleaned_text", ""),
            ocr_confidence = overall_conf,
        )
        # Update DB with structured fields
        if claim_id and extraction:
            try:
                async with state.db.acquire() as conn:
                    import json as _json
                    await conn.execute(
                        "UPDATE documents SET extracted_fields = $1, ocr_status = 'complete' WHERE id = $2",
                        _json.dumps({
                            "document_type":    doc_type,
                            "structured":       extraction["extracted_fields"],
                            "field_confidence": extraction["field_confidence"],
                            "llm_used":         extraction["llm_used"],
                            "raw_text":         ocr["raw_text"],
                            "raw_text_preview": ocr["raw_text"][:500],
                            "ocr_confidence":   ocr["confidence"].get("overall", 0),
                            "ocr_method":       ocr.get("method", "tesseract"),
                        }),
                        uuid.UUID(doc_id),
                    )
            except Exception as e:
                print(f"[upload] DB update warning: {e}")
    except Exception as e:
        print(f"[upload] Phase 2 extraction warning: {e}")

    # 4.5. Phase 3 — Benchmark comparison (runs after extraction)
    audit_report = None
    if extraction and claim_id:
        try:
            from shared.benchmark_engine import run_benchmark_comparison
            async with state.db.acquire() as conn:
                claim_row = await conn.fetchrow(
                    "SELECT procedure_code, hospital_id, amount FROM claims WHERE id = $1",
                    uuid.UUID(claim_id),
                )
                fraud_row = await conn.fetchrow(
                    "SELECT composite_score FROM fraud_scores WHERE claim_id = $1 ORDER BY scored_at DESC LIMIT 1",
                    uuid.UUID(claim_id),
                )
                # Fetch ALL previously extracted fields for this claim (all documents)
                all_doc_rows = await conn.fetch(
                    "SELECT extracted_fields, original_name FROM documents WHERE claim_id = $1 ORDER BY created_at ASC",
                    uuid.UUID(claim_id),
                )

                claim_amount = float(claim_row["amount"]) if claim_row else 0.0
                proc_code    = claim_row["procedure_code"] if claim_row else "GEN001"
                hosp_id      = claim_row["hospital_id"]    if claim_row else "HOSP-001"
                fraud_score  = float(fraud_row["composite_score"]) if fraud_row else 0.0

                # Merge extracted fields from ALL documents for this claim
                # Priority for procedure: hospital_bill > discharge_summary
                # Priority for amounts:   hospital_bill > discharge_summary
                # Priority for diagnosis: discharge_summary fills if procedure missing
                merged = {}
                procedure_fields = ["procedure", "procedure_name", "surgery", "operation", "treatment"]
                amount_fields    = ["total_amount", "room_charges", "doctor_fee", "ot_charges",
                                    "medicine_charges", "other_charges"]
                diagnosis_fields = ["diagnosis", "condition", "procedures"]

                # First pass: collect all docs separately
                all_extracted = []
                for row in all_doc_rows:
                    raw = row["extracted_fields"] or {}
                    if isinstance(raw, str):
                        try: raw = json.loads(raw)
                        except: raw = {}
                    fields = raw.get("structured", raw)
                    all_extracted.append((row["original_name"] or "", fields))

                # Also add current extraction
                cur = extraction["extracted_fields"]
                if isinstance(cur, str):
                    try: cur = json.loads(cur)
                    except: cur = {}
                cur_fields = cur.get("structured", cur)
                fname = file.filename or ""
                all_extracted.append((fname, cur_fields))

                # Merge: procedure fields — prefer hospital bill (has "Procedure: X" line)
                for name, fields in all_extracted:
                    for k in procedure_fields:
                        if fields.get(k) and not merged.get(k):
                            merged[k] = fields[k]

                # Merge: amount fields — prefer any doc that has them
                for name, fields in all_extracted:
                    for k in amount_fields:
                        if fields.get(k) and not merged.get(k):
                            merged[k] = fields[k]

                # Merge: diagnosis — only if no procedure found yet
                if not any(merged.get(k) for k in procedure_fields):
                    for name, fields in all_extracted:
                        for k in diagnosis_fields:
                            v = fields.get(k)
                            if v and isinstance(v, str) and len(v) > 3:
                                merged["diagnosis"] = v
                                break
                            if v and isinstance(v, list) and v:
                                merged["diagnosis"] = str(v[0])
                                break

                # Fill any remaining fields
                for name, fields in all_extracted:
                    for k, v in fields.items():
                        if v and not merged.get(k):
                            merged[k] = v

                ocr_amount       = float(merged.get("total_amount") or 0)
                mismatch_result  = None

                # ── Mismatch validation — BEFORE benchmark ─────────────────
                if ocr_amount > 0:
                    from shared.mismatch_validator import validate_amounts
                    mv = validate_amounts(
                        submitted_amount = claim_amount,
                        ocr_amount       = ocr_amount,
                        claim_id         = claim_id,
                    )
                    mismatch_result = mv.to_dict()

                    if mv.hard_stop:
                        # ── HARD STOP: DB write BEFORE Kafka (idempotency safe) ────────
                        # Check idempotency — do not emit duplicate DLQ events
                        already_stopped = await conn.fetchval(
                            "SELECT id FROM claim_exceptions WHERE claim_id = $1 "
                            "AND reason LIKE $2 LIMIT 1",
                            claim_id, f"%{mv.mismatch_type}%",
                        )
                        if not already_stopped:
                            await conn.execute(
                                "UPDATE claims SET status = 'MANUAL_REVIEW' WHERE id = $1",
                                uuid.UUID(claim_id),
                            )
                            await conn.execute(
                                """INSERT INTO claim_exceptions
                                   (claim_id, agent, reason, risk_level, metadata)
                                   VALUES ($1, $2, $3, $4, $5)""",
                                claim_id, "bff_hospital",
                                mv.internal_reason, mv.risk_level,
                                json.dumps({
                                    "mismatch_type":    mv.mismatch_type,
                                    "submitted_amount": mv.submitted_amount,
                                    "ocr_amount":       mv.ocr_amount,
                                    "difference":       mv.difference,
                                    "percentage_diff":  mv.percentage_diff,
                                    "mismatch_result":  mv.to_dict(),
                                }),
                            )
                            try:
                                await state.producer.send(
                                    "claims.exceptions",
                                    value={
                                        "claim_id":     claim_id,
                                        "agent":        "bff_hospital",
                                        "reason":       mv.internal_reason,
                                        "risk_level":   mv.risk_level,
                                        "mismatch_type": mv.mismatch_type,
                                        "submitted_amount": mv.submitted_amount,
                                        "ocr_amount":   mv.ocr_amount,
                                        "timestamp":    datetime.utcnow().isoformat(),
                                    },
                                    key=claim_id.encode(),
                                )
                            except Exception as kafka_err:
                                print(f"[upload] DLQ Kafka emit failed (DB already written): {kafka_err}")
                        print(f"[upload] MISMATCH HARD STOP claim_id={claim_id} "
                              f"type={mv.mismatch_type} pct={mv.percentage_diff:.1%} "
                              f"idempotent={'skipped' if already_stopped else 'written'}")
                        # ── CRITICAL: do NOT call benchmark_engine or decision_agent ──
                        audit_report = {
                            "claim_id":       claim_id,
                            "audit_decision": "REQUIRES_MANUAL_REVIEW",
                            "mismatch_type":  mv.mismatch_type,
                            "submitted_amount": mv.submitted_amount,
                            "ocr_amount":     mv.ocr_amount,
                            "total_billed":   mv.ocr_amount,
                            "total_approved": None,
                            "total_excess":   None,
                            "deviations":     [],
                            "hard_stop":      True,
                            "patient_message": mv.patient_message,
                        }
                        # EXIT — benchmark and decision pipelines must not run
                    else:
                        # ── NORMAL FLOW: OCR amount is ground truth ────────────────────
                        # Use validated amount — OCR overrides submitted when PDF exists
                        claim_amount = mv.use_amount
                        merged["total_amount"] = mv.use_amount

                        print(f"[upload] Phase 3 benchmark: claim_amount={claim_amount} "
                              f"extracted_total={merged.get('total_amount')} "
                              f"procedure='{merged.get('procedure') or merged.get('diagnosis', '')}' "
                              f"proc={proc_code}")

                        audit_report = await run_benchmark_comparison(
                            conn           = conn,
                            claim_id       = claim_id,
                            procedure_code = proc_code,
                            hospital_id    = hosp_id,
                            extracted      = merged,
                            fraud_score    = fraud_score,
                            claim_amount   = claim_amount,
                        )
                else:
                    # ── No OCR amount: use claim_amount, no mismatch check ─────────────
                    print(f"[upload] Phase 3 benchmark (no OCR amount): claim_amount={claim_amount} "
                          f"proc={proc_code}")

                    audit_report = await run_benchmark_comparison(
                        conn           = conn,
                        claim_id       = claim_id,
                        procedure_code = proc_code,
                        hospital_id    = hosp_id,
                        extracted      = merged,
                        fraud_score    = fraud_score,
                        claim_amount   = claim_amount,
                    )
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[upload] Phase 3 benchmark warning: {e}")

    # 5. Emit Kafka event with full extraction
    ocr_event = {
        "event_type":    "claim.audit.complete",
        "claim_id":      claim_id,
        "document_id":   doc_id,
        "document_type": doc_type,
        "minio_key":     minio_key,
        "data": {
            "raw_text":         ocr["raw_text"],
            "cleaned_text":     ocr.get("cleaned_text", ""),
            "confidence":       ocr["confidence"],
            "page_count":       ocr["page_count"],
            "is_pdf":           ocr["is_pdf"],
            "processing_time_ms": ocr.get("processing_time_ms", 0),
            "structured":       extraction["extracted_fields"] if extraction else {},
            "field_confidence": extraction["field_confidence"] if extraction else {},
            "llm_used":         extraction["llm_used"] if extraction else False,
        },
        "timestamp": datetime.utcnow().isoformat(),
    }

    if claim_id and state.kafka_producer:
        try:
            await state.kafka_producer.send(
                "claim.audit.complete", value=ocr_event, key=claim_id.encode()
            )
            print(f"[upload] Kafka emitted claim.audit.complete for {claim_id}")
        except Exception as e:
            print(f"[upload] Kafka emit warning: {e}")

    return {
        "document_id":        doc_id,
        "minio_key":          minio_key,
        "minio_uploaded":     minio_ok,
        "filename":           file.filename,
        "file_size_bytes":    len(content),
        "document_type":      doc_type,
        "ocr_status":         ocr.get("ocr_status", "ocr_done"),
        "processing_time_ms": ocr.get("processing_time_ms", 0),
        "raw_text":           ocr["raw_text"],
        "cleaned_text":       ocr.get("cleaned_text", ""),
        "confidence":         ocr["confidence"],
        "page_count":         ocr["page_count"],
        "method":             ocr["method"],
        "kafka_emitted":      bool(claim_id),
        "extraction":         extraction or {},
        "audit_report":       audit_report or {},
    }


@app.put("/api/claims/{claim_id}/documents")
async def upload_document_legacy(
    claim_id: str,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """Legacy endpoint — proxies to new upload pipeline."""
    return await upload_and_ocr(file=file, claim_id=claim_id, user=user)


# ── Analytics ─────────────────────────────────────────────────────────────────

@app.get("/api/analytics/summary")
async def analytics_summary(user: dict = Depends(get_current_user)):
    hospital_id = user.get("hospital_id", "HOSP-001")
    async with state.db.acquire() as conn:
        total = await conn.fetchval("SELECT COUNT(*) FROM claims WHERE hospital_id = $1", hospital_id)
        settled = await conn.fetchval("SELECT COUNT(*) FROM claims WHERE hospital_id = $1 AND status = 'SETTLED'", hospital_id)
        rejected = await conn.fetchval("SELECT COUNT(*) FROM claims WHERE hospital_id = $1 AND status = 'REJECTED'", hospital_id)
        total_amount = await conn.fetchval("SELECT COALESCE(SUM(amount), 0) FROM claims WHERE hospital_id = $1", hospital_id)
        by_status = await conn.fetch(
            "SELECT status, COUNT(*) as count FROM claims WHERE hospital_id = $1 GROUP BY status",
            hospital_id,
        )
    return {
        "total_claims": total,
        "settled": settled,
        "rejected": rejected,
        "total_amount": float(total_amount),
        "by_status": [dict(r) for r in by_status],
    }


@app.get("/health")
async def health():
    return {"status": "ok", "bff": "hospital"}


socket_app = socketio.ASGIApp(sio, app)
