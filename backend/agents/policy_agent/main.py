"""
AutonomousClaim — Policy Agent (3-Tier)

Tier 1: JSON config rule engine
Tier 2: XGBoost ML model
Tier 3: RAG retrieval (Qdrant) + LLM (via LLM Gateway)
"""
from __future__ import annotations
import asyncio, json, os, re, uuid
from datetime import datetime
from pathlib import Path

import asyncpg
import httpx
import numpy as np
from shared.db.pool import create_pool
from shared.rag.pipeline import setup_rag, retrieve_relevant_clauses
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from fastapi import FastAPI

POSTGRES_URL    = os.getenv("POSTGRES_URL",    "postgresql://ac_user:ac_pass@localhost:5432/autonomous_claim")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
LLM_GATEWAY_URL = os.getenv("LLM_GATEWAY_URL", "http://llm-gateway:8210")

app = FastAPI(title="Policy Agent")

_policy_config  = {}
_tier2_model    = None
_tier2_scaler   = None
_rag_ready      = False

CATEGORY_RISK = {
    "surgery": 0.2, "cardiac": 0.4, "orthopedic": 0.3,
    "maternity": 0.1, "general": 0.1, "neurology": 0.5,
    "urology": 0.2, "excluded": 0.95, "unknown": 0.3,
}


def _load_config() -> dict:
    for p in [Path("/app/config/policy_rules.json"), Path("config/policy_rules.json")]:
        if p.exists():
            cfg = json.loads(p.read_text())
            print(f"[policy_agent] config: {len(cfg['procedures'])} procedures")
            return cfg
    return {
        "version": "inline-1.0", "max_sum_insured": 500000, "min_claim_amount": 5000,
        "procedures": {
            "LAP001": {"name": "Laparoscopic Surgery",      "covered": True,  "max_amount": 300000, "clauses": ["Clause 4.1","Clause 4.3"], "category": "surgery"},
            "LAP002": {"name": "Lap Cholecystectomy",       "covered": True,  "max_amount": 250000, "clauses": ["Clause 4.1","Clause 4.3"], "category": "surgery"},
            "CAR001": {"name": "Cardiac Catheterization",   "covered": True,  "max_amount": 450000, "clauses": ["Clause 4.1","Clause 5.2"], "category": "cardiac"},
            "ORT001": {"name": "Orthopedic Reconstruction", "covered": True,  "max_amount": 400000, "clauses": ["Clause 4.4","Clause 4.1"], "category": "orthopedic"},
            "ORT002": {"name": "Joint Replacement",         "covered": True,  "max_amount": 480000, "clauses": ["Clause 4.4","Clause 4.5"], "category": "orthopedic"},
            "MAT001": {"name": "Maternity Delivery",        "covered": True,  "max_amount": 80000,  "clauses": ["Clause 6.1"],              "category": "maternity"},
            "NEU001": {"name": "Neurology Procedure",       "covered": True,  "max_amount": 350000, "clauses": ["Clause 4.1","Clause 5.4"], "category": "neurology"},
            "URO001": {"name": "Urology Procedure",         "covered": True,  "max_amount": 200000, "clauses": ["Clause 4.6"],              "category": "urology"},
            "GEN001": {"name": "General Surgery",           "covered": True,  "max_amount": 200000, "clauses": ["Clause 4.1"],              "category": "general"},
            "GEN002": {"name": "General Procedure",         "covered": True,  "max_amount": 150000, "clauses": ["Clause 4.1"],              "category": "general"},
            "COS001": {"name": "Cosmetic Procedure",        "covered": False, "max_amount": 0,      "clauses": ["Clause 9.1","Clause 9.2"], "category": "excluded",
                       "exclusion_reason": "Cosmetic procedures excluded under Clause 9.2. Elective aesthetic procedures are not covered."},
            "DEN001": {"name": "Dental Procedure",          "covered": False, "max_amount": 0,      "clauses": ["Clause 9.1","Clause 9.3"], "category": "excluded",
                       "exclusion_reason": "Routine dental excluded under Clause 9.3."},
            "EXP001": {"name": "Experimental Treatment",   "covered": False, "max_amount": 0,      "clauses": ["Clause 9.1","Clause 9.5"], "category": "excluded",
                       "exclusion_reason": "Experimental treatments excluded under Clause 9.5."},
        }
    }


def _build_tier2():
    try:
        import xgboost as xgb
        from sklearn.preprocessing import StandardScaler
        from sklearn.model_selection import train_test_split

        rng = np.random.default_rng(99)
        n   = 2000
        amounts    = rng.lognormal(11.5, 0.8, n).clip(5000, 500000)
        proc_risks = rng.choice(list(CATEGORY_RISK.values()), n)
        limits     = rng.choice([80000,150000,200000,300000,350000,400000,450000,480000], n).astype(float)
        limit_ratio = np.clip(amounts / limits, 0, 3)
        amt_ratio   = amounts / 500000
        is_excluded = (proc_risks == 0.95).astype(float)
        is_cardiac  = (proc_risks == 0.4).astype(float)
        is_mat      = (proc_risks == 0.1).astype(float)

        X = np.column_stack([amt_ratio, proc_risks, limit_ratio, is_excluded, is_cardiac, is_mat])
        y = ((is_excluded == 0) & (amounts >= 5000) & (amounts <= limits * 1.5) & (proc_risks < 0.9)).astype(int)

        X_tr, X_v, y_tr, y_v = train_test_split(X, y, test_size=0.2, random_state=99)
        sc = StandardScaler()
        X_tr = sc.fit_transform(X_tr); X_v = sc.transform(X_v)

        m = xgb.XGBClassifier(n_estimators=100, max_depth=4, learning_rate=0.1,
                               use_label_encoder=False, eval_metric="logloss",
                               random_state=99, tree_method="hist")
        m.fit(X_tr, y_tr, eval_set=[(X_v, y_v)], verbose=False)
        print(f"[policy_agent] Tier2 XGBoost acc={m.score(X_v,y_v):.3f}")
        return m, sc
    except Exception as e:
        print(f"[policy_agent] Tier2 failed: {e}")
        return None, None


def _tier2_prob(amount: float, proc_code: str) -> float:
    if not _tier2_model:
        return 0.8
    proc  = _policy_config.get("procedures", {}).get(proc_code, {})
    cat   = proc.get("category", "unknown")
    risk  = CATEGORY_RISK.get(cat, 0.3)
    limit = proc.get("max_amount", 300000)
    feats = np.array([[amount/500000, risk, amount/max(limit,1),
                       1.0 if cat=="excluded" else 0.0,
                       1.0 if cat=="cardiac"  else 0.0,
                       1.0 if cat=="maternity" else 0.0]])
    scaled = _tier2_scaler.transform(feats)
    return float(_tier2_model.predict_proba(scaled)[0][1])


def _tier1(amount: float, proc_code: str) -> dict:
    cfg   = _policy_config
    procs = cfg.get("procedures", {})
    mi    = cfg.get("min_claim_amount", 5000)
    ms    = cfg.get("max_sum_insured", 500000)

    if amount < mi:
        return dict(tier=1, escalate=False, eligible=False, approved_amount=0,
                    rejection_reason=f"₹{amount:,.0f} below inpatient minimum ₹{mi:,.0f}.",
                    cited_clauses=["Clause 4.2 - Inpatient Criteria"], confidence=0.99)

    p = procs.get(proc_code)
    if p and not p.get("covered", True):
        return dict(tier=1, escalate=False, eligible=False, approved_amount=0,
                    rejection_reason=p.get("exclusion_reason", f"{p['name']} excluded."),
                    cited_clauses=p.get("clauses", ["Clause 9.1"]), confidence=0.99)

    if not p:
        return dict(tier=1, escalate=True, eligible=None, approved_amount=None,
                    rejection_reason=None, cited_clauses=[], confidence=0.5)

    cap = min(p.get("max_amount", ms), ms)
    if amount > cap * 1.5:
        return dict(tier=1, escalate=True, eligible=None, approved_amount=None,
                    rejection_reason=None, cited_clauses=p.get("clauses", []), confidence=0.6)
    if amount > cap:
        return dict(tier=1, escalate=False, eligible=True, approved_amount=cap,
                    rejection_reason=None,
                    cited_clauses=p.get("clauses", []) + ["Clause 3.1 - Sum Insured Limit"], confidence=0.95)

    return dict(tier=1, escalate=False, eligible=True, approved_amount=amount,
                rejection_reason=None, cited_clauses=p.get("clauses", []), confidence=0.97)


async def _tier3(claim_id: str, amount: float, proc_code: str, proc_name: str,
                  t1: dict, t2: float) -> dict:
    clauses = retrieve_relevant_clauses(
        f"Insurance claim {proc_name} ₹{amount:,.0f}. Coverage limits and exclusions?", top_k=4)
    context = "\n\n".join(f"[Score {c['score']:.2f}] {c['text']}" for c in clauses) or "No clauses retrieved."

    prompt = f"""You are an insurance policy expert.

CLAIM: Procedure={proc_name} ({proc_code}), Amount=₹{amount:,.0f}
Tier1 Result: {t1.get('escalate','N/A')}, Tier2 ML Score: {t2:.2%}

POLICY CONTEXT:
{context}

Respond with ONLY valid JSON:
{{"eligible":true/false,"approved_amount":<number>,"reasoning":"<2-3 sentences>","cited_clauses":["<clause1>","<clause2>"],"confidence":<0.0-1.0>}}"""

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.post(f"{LLM_GATEWAY_URL}/llm/generate",
                                  json={"prompt": prompt, "claim_id": claim_id,
                                        "use_case": "policy_rag", "max_tokens": 350})
            r.raise_for_status()
            data = r.json()
        m = re.search(r'\{.*\}', data["text"], re.DOTALL)
        if m:
            parsed = json.loads(m.group())
            return dict(tier=3,
                        eligible=parsed.get("eligible", True),
                        approved_amount=parsed.get("approved_amount", amount),
                        rejection_reason=None if parsed.get("eligible") else parsed.get("reasoning"),
                        cited_clauses=parsed.get("cited_clauses", []),
                        confidence=parsed.get("confidence", 0.80),
                        llm_reasoning=parsed.get("reasoning", ""),
                        rag_chunks_used=len(clauses),
                        fallback=data.get("fallback", False))
    except Exception as e:
        print(f"[policy_agent] Tier3 error: {e}")

    # T2 fallback
    elig = t2 > 0.5
    p    = _policy_config.get("procedures", {}).get(proc_code, {})
    return dict(tier="2_fallback", eligible=elig,
                approved_amount=min(amount, p.get("max_amount", 500000)) if elig else 0,
                rejection_reason=None if elig else f"ML confidence {t2:.0%} below threshold.",
                cited_clauses=t1.get("cited_clauses", ["Clause 4.1"]),
                confidence=t2, fallback=True)


async def _evaluate(claim_id: str, amount: float, proc_code: str) -> dict:
    t1 = _tier1(amount, proc_code)
    if not t1.get("escalate"):
        return t1
    t2 = _tier2_prob(amount, proc_code)
    if _rag_ready:
        proc_name = _policy_config.get("procedures", {}).get(proc_code, {}).get("name", proc_code)
        return await _tier3(claim_id, amount, proc_code, proc_name, t1, t2)
    elig = t2 > 0.5
    p    = _policy_config.get("procedures", {}).get(proc_code, {})
    return dict(tier=2, eligible=elig,
                approved_amount=min(amount, p.get("max_amount", 500000)) if elig else 0,
                rejection_reason=None if elig else f"ML confidence {t2:.0%}.",
                cited_clauses=p.get("clauses", ["Clause 4.1"]), confidence=t2)


class State:
    db: asyncpg.Pool; producer: AIOKafkaProducer; consumer: AIOKafkaConsumer

state = State()


@app.on_event("startup")
async def startup():
    global _policy_config, _tier2_model, _tier2_scaler, _rag_ready
    _policy_config            = _load_config()
    _tier2_model, _tier2_scaler = _build_tier2()
    _rag_ready                = setup_rag()
    state.db = await create_pool(POSTGRES_URL, min_size=2, max_size=5)
    state.producer = AIOKafkaProducer(bootstrap_servers=KAFKA_BOOTSTRAP,
                                      value_serializer=lambda v: json.dumps(v, default=str).encode())
    await state.producer.start()
    state.consumer = AIOKafkaConsumer("claims.policy.evaluation.requested",
                                      bootstrap_servers=KAFKA_BOOTSTRAP,
                                      group_id="policy_agent",
                                      value_deserializer=lambda m: json.loads(m.decode()))
    await state.consumer.start()
    asyncio.create_task(_process())
    print(f"[policy_agent] started — T2={_tier2_model is not None} RAG={_rag_ready}")


@app.on_event("shutdown")
async def shutdown():
    await state.consumer.stop(); await state.producer.stop(); await state.db.close()


async def _process():
    async for msg in state.consumer:
        ev = msg.value; cid = ev.get("claim_id")
        if cid:
            try: await _handle(cid, ev)
            except Exception as e: print(f"[policy_agent] ERROR {cid}: {e}")


async def _handle(claim_id: str, event: dict):
    print(f"[policy_agent] evaluating {claim_id}")
    async with state.db.acquire() as conn:
        claim = await conn.fetchrow(
            "SELECT amount, procedure_code, patient_id FROM claims WHERE id=$1", uuid.UUID(claim_id))
    if not claim: return

    amount = float(claim["amount"]); proc = claim["procedure_code"] or "GEN001"
    result = await _evaluate(claim_id, amount, proc)

    eligible = result.get("eligible", True)
    approved = result.get("approved_amount", amount) or amount
    tier     = result.get("tier", 1)

    async with state.db.acquire() as conn:
        await conn.execute(
            """INSERT INTO policy_evaluations
               (claim_id,policy_id,tier_used,eligible,approved_amount,rejection_reason,cited_clauses,confidence)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8)""",
            uuid.UUID(claim_id),
            f"POLICY-{_policy_config.get('version','1.0')}-{proc}",
            int(str(tier).split("_")[0]) if str(tier)[0].isdigit() else 1,
            eligible, float(approved) if eligible else None,
            result.get("rejection_reason"),
            result.get("cited_clauses", []),
            result.get("confidence", 0.9))

    tier_label = f"Tier {tier}"
    explanation = (
        f"Policy {'approved' if eligible else 'rejected'} via {tier_label}. "
        + (f"Approved: ₹{float(approved):,.0f}. " if eligible else f"Reason: {result.get('rejection_reason','')} ")
        + (f"LLM: {result.get('llm_reasoning','')}" if result.get("llm_reasoning") else "")
        + f" Confidence: {result.get('confidence',0.9):.0%}."
    )

    payload = dict(claim_id=claim_id, eligible=eligible,
                   approved_amount=float(approved) if eligible else 0,
                   rejection_reason=result.get("rejection_reason"),
                   cited_clauses=result.get("cited_clauses", []),
                   confidence=result.get("confidence", 0.9),
                   tier_used=tier, rag_chunks_used=result.get("rag_chunks_used", 0),
                   timestamp=datetime.utcnow().isoformat())

    await state.producer.send("claims.policy.evaluated", value=payload, key=claim_id.encode())
    await state.producer.send("claims.events.all", value=dict(
        claim_id=claim_id, agent="policy_agent", status="POLICY_EVALUATION",
        explanation=explanation, cited_clauses=result.get("cited_clauses", []),
        timestamp=datetime.utcnow().isoformat(),
        metadata=dict(eligible=eligible, tier=str(tier),
                      approved_amount=float(approved) if eligible else 0,
                      rag_chunks=result.get("rag_chunks_used", 0))),
        key=claim_id.encode())
    print(f"[policy_agent] done {claim_id} tier={tier} eligible={eligible}")


@app.get("/health")
async def health():
    return dict(status="ok", agent="policy_agent",
                tier2_ready=_tier2_model is not None, rag_ready=_rag_ready)
