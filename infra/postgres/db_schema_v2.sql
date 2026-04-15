-- AutonomousClaim v4 → v5 Schema Extensions
-- Run AFTER init.sql (which creates the base tables)
-- Idempotent: all statements use IF NOT EXISTS or ON CONFLICT DO NOTHING

-- ── New table: procedure_benchmarks ──────────────────────────────────────────
-- Replaces hardcoded PROCEDURE_BENCHMARKS dict in benchmark_engine.py
-- hospital_id = 'DEFAULT' means applies to all hospitals unless overridden

CREATE TABLE IF NOT EXISTS procedure_benchmarks (
    id              BIGSERIAL PRIMARY KEY,
    procedure_code  TEXT        NOT NULL,   -- normalized key: CARDIAC_BYPASS, KNEE_REPLACEMENT, etc.
    hospital_id     TEXT        NOT NULL DEFAULT 'DEFAULT',
    item_key        TEXT        NOT NULL,   -- room_charges | doctor_fee | ot_charges | medicine_charges | consumables
    benchmark_value NUMERIC(14,2) NOT NULL CHECK (benchmark_value >= 0),
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(procedure_code, hospital_id, item_key)
);

CREATE INDEX IF NOT EXISTS idx_proc_bench_code ON procedure_benchmarks(procedure_code);
CREATE INDEX IF NOT EXISTS idx_proc_bench_hosp ON procedure_benchmarks(hospital_id);

-- ── New table: procedure_risk ─────────────────────────────────────────────────
-- Replaces hardcoded PROCEDURE_RISK dict in fraud_agent.py

CREATE TABLE IF NOT EXISTS procedure_risk (
    id             BIGSERIAL PRIMARY KEY,
    procedure_code TEXT           NOT NULL UNIQUE,
    risk_score     NUMERIC(5,4)   NOT NULL CHECK (risk_score BETWEEN 0 AND 1),
    description    TEXT,
    created_at     TIMESTAMPTZ DEFAULT NOW()
);

-- ── New table: claim_decisions ────────────────────────────────────────────────
-- Persists payout math from decision_agent (total_excess, rejection_amount, payout)

CREATE TABLE IF NOT EXISTS claim_decisions (
    id                       BIGSERIAL PRIMARY KEY,
    claim_id                 TEXT        NOT NULL UNIQUE,
    decision                 TEXT        NOT NULL,   -- approve | manual_review | reject
    composite_risk           FLOAT       NOT NULL,
    fraud_score              FLOAT       NOT NULL,
    billed_total             NUMERIC(14,2),
    benchmark_approved_total NUMERIC(14,2),
    payout_amount            NUMERIC(14,2),
    total_excess             NUMERIC(14,2),
    rejection_amount         NUMERIC(14,2),
    rule_applied             TEXT,
    risk_breakdown           JSONB DEFAULT '{}',
    cited_clauses            JSONB DEFAULT '[]',
    decided_at               TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_claim_decisions_claim ON claim_decisions(claim_id);
CREATE INDEX IF NOT EXISTS idx_claim_decisions_decision ON claim_decisions(decision);

-- ── New table: claims.exceptions DLQ log ─────────────────────────────────────
-- Persistent log of all events that were routed to claims.exceptions Kafka topic

CREATE TABLE IF NOT EXISTS claim_exceptions (
    id         BIGSERIAL PRIMARY KEY,
    claim_id   TEXT,
    agent      TEXT,
    reason     TEXT,
    resolved   BOOLEAN     DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_exceptions_claim ON claim_exceptions(claim_id);
CREATE INDEX IF NOT EXISTS idx_exceptions_resolved ON claim_exceptions(resolved);

-- ── Seed: procedure_benchmarks (replaces hardcoded dict) ─────────────────────

INSERT INTO procedure_benchmarks (procedure_code, hospital_id, item_key, benchmark_value) VALUES
-- HYSTERECTOMY
('HYSTERECTOMY', 'DEFAULT', 'room_charges',     17500),
('HYSTERECTOMY', 'DEFAULT', 'doctor_fee',        40000),
('HYSTERECTOMY', 'DEFAULT', 'ot_charges',        28000),
('HYSTERECTOMY', 'DEFAULT', 'medicine_charges',  14217),
('HYSTERECTOMY', 'DEFAULT', 'consumables',        1469),
-- KNEE_REPLACEMENT
('KNEE_REPLACEMENT', 'DEFAULT', 'room_charges',     28000),
('KNEE_REPLACEMENT', 'DEFAULT', 'doctor_fee',        40000),
('KNEE_REPLACEMENT', 'DEFAULT', 'ot_charges',        35000),
('KNEE_REPLACEMENT', 'DEFAULT', 'medicine_charges',  13658),
('KNEE_REPLACEMENT', 'DEFAULT', 'consumables',        2171),
-- HIP_REPLACEMENT
('HIP_REPLACEMENT', 'DEFAULT', 'room_charges',     24000),
('HIP_REPLACEMENT', 'DEFAULT', 'doctor_fee',        45000),
('HIP_REPLACEMENT', 'DEFAULT', 'ot_charges',        40000),
('HIP_REPLACEMENT', 'DEFAULT', 'medicine_charges',  15000),
('HIP_REPLACEMENT', 'DEFAULT', 'consumables',        2000),
-- SPINAL_FUSION
('SPINAL_FUSION', 'DEFAULT', 'room_charges',     35000),
('SPINAL_FUSION', 'DEFAULT', 'doctor_fee',        55000),
('SPINAL_FUSION', 'DEFAULT', 'ot_charges',        50000),
('SPINAL_FUSION', 'DEFAULT', 'medicine_charges',  14261),
('SPINAL_FUSION', 'DEFAULT', 'consumables',        2396),
-- CARDIAC_BYPASS
('CARDIAC_BYPASS', 'DEFAULT', 'room_charges',     30000),
('CARDIAC_BYPASS', 'DEFAULT', 'doctor_fee',        80000),
('CARDIAC_BYPASS', 'DEFAULT', 'ot_charges',       120000),
('CARDIAC_BYPASS', 'DEFAULT', 'medicine_charges',  30000),
('CARDIAC_BYPASS', 'DEFAULT', 'consumables',        5000),
-- ANGIOPLASTY
('ANGIOPLASTY', 'DEFAULT', 'room_charges',     20000),
('ANGIOPLASTY', 'DEFAULT', 'doctor_fee',        50000),
('ANGIOPLASTY', 'DEFAULT', 'ot_charges',        80000),
('ANGIOPLASTY', 'DEFAULT', 'medicine_charges',  20000),
('ANGIOPLASTY', 'DEFAULT', 'consumables',        3000),
-- LAPAROSCOPIC
('LAPAROSCOPIC', 'DEFAULT', 'room_charges',     12000),
('LAPAROSCOPIC', 'DEFAULT', 'doctor_fee',        25000),
('LAPAROSCOPIC', 'DEFAULT', 'ot_charges',        30000),
('LAPAROSCOPIC', 'DEFAULT', 'medicine_charges',   8000),
('LAPAROSCOPIC', 'DEFAULT', 'consumables',         1500),
-- APPENDECTOMY
('APPENDECTOMY', 'DEFAULT', 'room_charges',      8000),
('APPENDECTOMY', 'DEFAULT', 'doctor_fee',        20000),
('APPENDECTOMY', 'DEFAULT', 'ot_charges',        22000),
('APPENDECTOMY', 'DEFAULT', 'medicine_charges',   6000),
('APPENDECTOMY', 'DEFAULT', 'consumables',         1200),
-- CATARACT
('CATARACT', 'DEFAULT', 'room_charges',      3000),
('CATARACT', 'DEFAULT', 'doctor_fee',        15000),
('CATARACT', 'DEFAULT', 'ot_charges',        12000),
('CATARACT', 'DEFAULT', 'medicine_charges',   3000),
('CATARACT', 'DEFAULT', 'consumables',          800),
-- MATERNITY_NORMAL
('MATERNITY_NORMAL', 'DEFAULT', 'room_charges',    12000),
('MATERNITY_NORMAL', 'DEFAULT', 'doctor_fee',       15000),
('MATERNITY_NORMAL', 'DEFAULT', 'ot_charges',        8000),
('MATERNITY_NORMAL', 'DEFAULT', 'medicine_charges',  5000),
('MATERNITY_NORMAL', 'DEFAULT', 'consumables',        1500),
-- MATERNITY_CSECTION
('MATERNITY_CSECTION', 'DEFAULT', 'room_charges',    18000),
('MATERNITY_CSECTION', 'DEFAULT', 'doctor_fee',       25000),
('MATERNITY_CSECTION', 'DEFAULT', 'ot_charges',       20000),
('MATERNITY_CSECTION', 'DEFAULT', 'medicine_charges',  8000),
('MATERNITY_CSECTION', 'DEFAULT', 'consumables',        2000),
-- GENERAL (fallback)
('GENERAL', 'DEFAULT', 'room_charges',     10000),
('GENERAL', 'DEFAULT', 'doctor_fee',        15000),
('GENERAL', 'DEFAULT', 'ot_charges',        20000),
('GENERAL', 'DEFAULT', 'medicine_charges',   8000),
('GENERAL', 'DEFAULT', 'consumables',         1500)
ON CONFLICT (procedure_code, hospital_id, item_key) DO NOTHING;

-- ── Seed: procedure_risk ──────────────────────────────────────────────────────

INSERT INTO procedure_risk (procedure_code, risk_score, description) VALUES
('LAP001', 0.15, 'Laparoscopic Surgery'),
('LAP002', 0.15, 'Laparoscopic Cholecystectomy'),
('CAR001', 0.35, 'Cardiac Catheterization'),
('ORT001', 0.25, 'Orthopedic Reconstruction'),
('ORT002', 0.30, 'Joint Replacement'),
('MAT001', 0.10, 'Maternity Delivery'),
('NEU001', 0.40, 'Neurology Procedure'),
('URO001', 0.20, 'Urology Procedure'),
('GEN001', 0.12, 'General Surgery'),
('GEN002', 0.12, 'General Procedure'),
('COS001', 0.90, 'Cosmetic Procedure'),
('DEN001', 0.70, 'Dental Procedure'),
('EXP001', 0.95, 'Experimental Treatment')
ON CONFLICT (procedure_code) DO NOTHING;

-- ── policy_config: replaces hardcoded POLICY_MAXIMUM / POLICY_LIMIT ──────────
-- Loaded at agent startup. Only one row with active=TRUE is used.

CREATE TABLE IF NOT EXISTS policy_config (
    id              SERIAL PRIMARY KEY,
    policy_name     TEXT           NOT NULL DEFAULT 'standard',
    max_sum_insured NUMERIC(14,2)  NOT NULL DEFAULT 500000 CHECK (max_sum_insured > 0),
    min_claim_amount NUMERIC(14,2) NOT NULL DEFAULT 5000   CHECK (min_claim_amount >= 0),
    active          BOOLEAN        NOT NULL DEFAULT TRUE,
    effective_date  DATE           NOT NULL DEFAULT CURRENT_DATE,
    notes           TEXT,
    created_at      TIMESTAMPTZ    DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_policy_config_active
    ON policy_config(active) WHERE active = TRUE;

INSERT INTO policy_config (policy_name, max_sum_insured, min_claim_amount, active, notes)
VALUES ('standard_v1', 500000, 5000, TRUE, 'Standard IndividualHealth policy — 5L sum insured')
ON CONFLICT DO NOTHING;
