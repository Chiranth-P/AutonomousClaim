-- AutonomousClaim — PostgreSQL 16 Init Schema (MVP)
-- Run automatically on first container start via docker-entrypoint-initdb.d

-- ── Extensions ────────────────────────────────────────────────────────────────

CREATE EXTENSION IF NOT EXISTS "pgcrypto";   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS "pg_trgm";    -- fuzzy search on claim IDs

-- ── Claims ────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS claims (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id      TEXT NOT NULL,
    hospital_id     TEXT NOT NULL,
    amount          NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    procedure_code  TEXT,
    status          TEXT NOT NULL DEFAULT 'SUBMITTED'
                    CHECK (status IN (
                        'SUBMITTED', 'DOCUMENT_PROCESSING', 'POLICY_EVALUATION',
                        'FRAUD_SCORING', 'DECISION', 'PAYMENT',
                        'SETTLED', 'REJECTED', 'MANUAL_REVIEW'
                    )),
    risk_lane       TEXT CHECK (risk_lane IN ('low', 'medium', 'high')),
    sla_deadline    TIMESTAMPTZ,             -- set at submission time
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claims_patient       ON claims(patient_id);
CREATE INDEX IF NOT EXISTS idx_claims_hospital      ON claims(hospital_id);
CREATE INDEX IF NOT EXISTS idx_claims_status        ON claims(status);
CREATE INDEX IF NOT EXISTS idx_claims_created       ON claims(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_claims_risk_lane     ON claims(risk_lane);
CREATE INDEX IF NOT EXISTS idx_claims_sla           ON claims(sla_deadline)
    WHERE status NOT IN ('SETTLED', 'REJECTED');

-- ── Claim Events (append-only — one row per agent transition) ────────────────

CREATE TABLE IF NOT EXISTS claim_events (
    id              BIGSERIAL PRIMARY KEY,
    claim_id        UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    agent           TEXT NOT NULL,
    status          TEXT NOT NULL,
    explanation     TEXT NOT NULL,       -- always populated (architecture contract)
    cited_clauses   JSONB DEFAULT '[]',  -- policy clause refs from Policy Agent
    metadata        JSONB DEFAULT '{}',  -- agent-specific data (fraud score, etc.)
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claim_events_claim_id ON claim_events(claim_id, created_at ASC);

-- ── Documents ─────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS documents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_id        UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    minio_key       TEXT NOT NULL,
    original_name   TEXT,
    mime_type       TEXT,
    size_bytes      BIGINT,
    ocr_status      TEXT DEFAULT 'pending'
                    CHECK (ocr_status IN ('pending', 'processing', 'complete', 'failed')),
    ocr_confidence  FLOAT,
    extracted_fields JSONB DEFAULT '{}',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_claim_id ON documents(claim_id);

-- ── Fraud Scores (persisted per claim for adjudication + audit) ───────────────

CREATE TABLE IF NOT EXISTS fraud_scores (
    id              BIGSERIAL PRIMARY KEY,
    claim_id        UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    composite_score FLOAT NOT NULL,
    tier_scores     JSONB DEFAULT '{}',
    shap_features   JSONB DEFAULT '[]',
    network_risk    JSONB DEFAULT '{}',
    duplicate_matches JSONB DEFAULT '[]',
    model_version   TEXT,
    scored_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_fraud_scores_claim_id ON fraud_scores(claim_id);

-- ── Policy Evaluations ────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS policy_evaluations (
    id              BIGSERIAL PRIMARY KEY,
    claim_id        UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    policy_id       TEXT NOT NULL,
    tier_used       SMALLINT NOT NULL DEFAULT 1,
    eligible        BOOLEAN NOT NULL,
    approved_amount NUMERIC(12, 2),
    rejection_reason TEXT,
    cited_clauses   JSONB DEFAULT '[]',
    confidence      FLOAT,
    evaluated_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_policy_evals_claim_id ON policy_evaluations(claim_id);

-- ── Notifications ─────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS notifications (
    id              BIGSERIAL PRIMARY KEY,
    patient_id      TEXT NOT NULL,
    claim_id        UUID REFERENCES claims(id),
    type            TEXT NOT NULL,   -- 'claim_submitted', 'document_missing', 'approved', 'rejected', 'settled'
    message         TEXT NOT NULL,
    read            BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_notifications_patient  ON notifications(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_unread   ON notifications(patient_id, read) WHERE read = FALSE;

-- ── Users (Hospital staff + Admin) ───────────────────────────────────────────

CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           TEXT UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('hospital_staff', 'hospital_admin', 'adjudicator', 'ops_admin')),
    hospital_id     TEXT,               -- NULL for admin users
    totp_secret     TEXT,               -- TOTP 2FA secret
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

-- ── Analytics helpers ─────────────────────────────────────────────────────────

-- Materialized view for fast admin analytics (refresh periodically)
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_daily_claim_stats AS
SELECT
    DATE_TRUNC('day', created_at) AS day,
    status,
    risk_lane,
    COUNT(*)                      AS claim_count,
    SUM(amount)                   AS total_amount,
    AVG(amount)                   AS avg_amount
FROM claims
GROUP BY 1, 2, 3
WITH DATA;

CREATE UNIQUE INDEX IF NOT EXISTS idx_mv_daily_stats ON mv_daily_claim_stats(day, status, risk_lane);

-- Auto-refresh trigger for updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER claims_updated_at
    BEFORE UPDATE ON claims
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- ── Feature Store (Fraud Agent offline features) ──────────────────────────────

CREATE TABLE IF NOT EXISTS patient_features (
    patient_id      TEXT PRIMARY KEY,
    claim_count     INTEGER DEFAULT 0,
    total_amount    NUMERIC(14, 2) DEFAULT 0,
    last_claim_date DATE,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS hospital_features (
    hospital_id     TEXT PRIMARY KEY,
    claim_count     INTEGER DEFAULT 0,
    avg_amount      NUMERIC(14, 2) DEFAULT 0,
    fraud_rate      FLOAT DEFAULT 0,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ── Observability / Decision Lineage ─────────────────────────────────────────

CREATE TABLE IF NOT EXISTS decision_traces (
    id          BIGSERIAL PRIMARY KEY,
    claim_id    TEXT NOT NULL,
    agent       TEXT NOT NULL,
    stage       TEXT NOT NULL,
    inputs      JSONB DEFAULT '{}',
    outputs     JSONB DEFAULT '{}',
    latency_ms  FLOAT,
    decision    TEXT,
    confidence  FLOAT,
    metadata    JSONB DEFAULT '{}',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_decision_traces_claim ON decision_traces(claim_id, created_at ASC);

CREATE TABLE IF NOT EXISTS ocr_metrics (
    id                BIGSERIAL PRIMARY KEY,
    claim_id          TEXT NOT NULL,
    doc_type          TEXT NOT NULL,
    ocr_confidence    FLOAT,
    fields_extracted  INTEGER,
    fields_total      INTEGER,
    extraction_rate   FLOAT,
    difficulty        TEXT,
    latency_ms        FLOAT,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ml_metrics (
    id            BIGSERIAL PRIMARY KEY,
    claim_id      TEXT NOT NULL,
    model_name    TEXT NOT NULL,
    score         FLOAT,
    risk_level    TEXT,
    top_features  JSONB DEFAULT '[]',
    latency_ms    FLOAT,
    created_at    TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS rag_metrics (
    id                BIGSERIAL PRIMARY KEY,
    claim_id          TEXT NOT NULL,
    query_preview     TEXT,
    chunks_retrieved  INTEGER,
    top_score         FLOAT,
    llm_tokens        INTEGER,
    llm_cost_usd      FLOAT,
    fallback_used     BOOLEAN,
    latency_ms        FLOAT,
    created_at        TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pipeline_metrics (
    id          BIGSERIAL PRIMARY KEY,
    claim_id    TEXT NOT NULL,
    stage       TEXT NOT NULL,
    latency_ms  FLOAT,
    status      TEXT DEFAULT 'ok',
    created_at  TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_pipeline_metrics_claim ON pipeline_metrics(claim_id);

-- ── Phase 3: Benchmark + Comparison Engine ───────────────────────────────────

CREATE TABLE IF NOT EXISTS approved_benchmarks (
    id              SERIAL PRIMARY KEY,
    procedure_code  TEXT NOT NULL,
    hospital_id     TEXT NOT NULL,
    item_name       TEXT NOT NULL,
    approved_amount NUMERIC(14,2) NOT NULL,
    policy_limit    NUMERIC(14,2) NOT NULL,
    final_benchmark NUMERIC(14,2) GENERATED ALWAYS AS (LEAST(approved_amount, policy_limit)) STORED,
    valid_from      DATE DEFAULT CURRENT_DATE,
    valid_to        DATE DEFAULT '2099-12-31',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(procedure_code, hospital_id, item_name)
);

CREATE TABLE IF NOT EXISTS claim_audit_reports (
    id              BIGSERIAL PRIMARY KEY,
    claim_id        TEXT NOT NULL UNIQUE,
    document_id     TEXT,
    billed_amounts  JSONB DEFAULT '{}',
    benchmark_amounts JSONB DEFAULT '{}',
    deviations      JSONB DEFAULT '{}',
    compliance_score FLOAT,
    fraud_score     FLOAT,
    total_billed    NUMERIC(14,2),
    total_approved  NUMERIC(14,2),
    total_excess    NUMERIC(14,2),
    audit_decision  TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_audit_claim ON claim_audit_reports(claim_id);

-- Seed benchmark data for all procedure types
INSERT INTO approved_benchmarks (procedure_code, hospital_id, item_name, approved_amount, policy_limit) VALUES
-- GEN001
('GEN001','HOSP-001','room_charges',4000,5000),('GEN001','HOSP-001','doctor_fee',8000,15000),
('GEN001','HOSP-001','ot_charges',15000,25000),('GEN001','HOSP-001','medicine_charges',5000,8000),
('GEN001','HOSP-002','room_charges',5000,5000),('GEN001','HOSP-002','doctor_fee',10000,15000),
('GEN001','HOSP-002','ot_charges',18000,25000),('GEN001','HOSP-002','medicine_charges',6000,8000),
-- GEN002
('GEN002','HOSP-001','room_charges',3000,5000),('GEN002','HOSP-001','doctor_fee',6000,10000),
('GEN002','HOSP-001','ot_charges',10000,15000),('GEN002','HOSP-001','medicine_charges',3000,5000),
-- CAR001
('CAR001','HOSP-001','room_charges',8000,10000),('CAR001','HOSP-001','doctor_fee',40000,60000),
('CAR001','HOSP-001','ot_charges',120000,200000),('CAR001','HOSP-001','medicine_charges',20000,30000),
('CAR001','HOSP-002','room_charges',10000,10000),('CAR001','HOSP-002','doctor_fee',50000,60000),
('CAR001','HOSP-002','ot_charges',150000,200000),('CAR001','HOSP-002','medicine_charges',25000,30000),
-- LAP001
('LAP001','HOSP-001','room_charges',4000,5000),('LAP001','HOSP-001','doctor_fee',15000,20000),
('LAP001','HOSP-001','ot_charges',30000,50000),('LAP001','HOSP-001','medicine_charges',8000,12000),
-- ORT001
('ORT001','HOSP-001','room_charges',5000,5000),('ORT001','HOSP-001','doctor_fee',20000,30000),
('ORT001','HOSP-001','ot_charges',60000,100000),('ORT001','HOSP-001','medicine_charges',15000,20000),
-- NEU001
('NEU001','HOSP-001','room_charges',8000,10000),('NEU001','HOSP-001','doctor_fee',30000,50000),
('NEU001','HOSP-001','ot_charges',80000,150000),('NEU001','HOSP-001','medicine_charges',20000,30000),
-- MAT001
('MAT001','HOSP-001','room_charges',3000,5000),('MAT001','HOSP-001','doctor_fee',8000,15000),
('MAT001','HOSP-001','ot_charges',0,0),('MAT001','HOSP-001','medicine_charges',5000,8000),
-- COS001 (excluded)
('COS001','HOSP-001','room_charges',0,0),('COS001','HOSP-001','doctor_fee',0,0),
('COS001','HOSP-001','ot_charges',0,0),('COS001','HOSP-001','medicine_charges',0,0)
ON CONFLICT DO NOTHING;

-- ── Phase 4: Disputes + Reports ───────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS disputes (
    id           BIGSERIAL PRIMARY KEY,
    claim_id     TEXT NOT NULL,
    letter_text  TEXT NOT NULL,
    status       TEXT DEFAULT 'draft',   -- draft | sent | resolved | rejected
    reason       TEXT,
    admin_note   TEXT,
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    updated_at   TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_disputes_claim ON disputes(claim_id);
CREATE INDEX IF NOT EXISTS idx_disputes_status ON disputes(status);

CREATE TABLE IF NOT EXISTS audit_reports_cache (
    claim_id    TEXT PRIMARY KEY,
    report_text TEXT NOT NULL,
    generated_at TIMESTAMPTZ DEFAULT NOW()
);
