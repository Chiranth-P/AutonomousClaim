"""
train_model.py — Offline XGBoost fraud model trainer.

Usage:
    python train_model.py [--output-dir models/]

Produces:
    models/fraud_model_v1.json          — XGBoost native format (no pickle)
    models/fraud_model_metadata.json    — feature names, mean, std, threshold metadata

NEVER imported by the inference service at runtime.
Must be run manually before deploying fraud_agent.
Idempotent: overwrites existing model files.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

# ── Feature specification (single source of truth) ────────────────────────────
# Any change here requires model retraining and a version bump.

FEATURE_NAMES: list[str] = [
    "claim_amount_normalized",   # amount / 500_000, clipped [0, 1]
    "patient_claim_count_norm",  # prior claims / 15, clipped [0, 1]
    "hospital_frequency_score",  # hospital claim count / 100, clipped [0, 1]
    "amount_vs_procedure_norm",  # (amount - typical) / (typical + 1), clipped [-1, 3]
    "days_since_last_claim_norm",# days / 365, clipped [0, 1]
    "is_high_value",             # 1 if amount > 300_000 else 0
    "procedure_risk_score",      # lookup from PROCEDURE_RISK_SCORES
    "amount_zscore",             # (amount - pop_mean) / pop_std, clipped [-3, 3]
]

MODEL_VERSION = "xgb-v2"

# Population statistics — computed from training distribution below.
# These are re-derived at training time; the metadata file is the authority.
POPULATION_MEAN = 150_000.0
POPULATION_STD  = 120_000.0

# Procedure-level risk priors (prior fraud base rate per procedure type).
# These are domain constants, not learned from data.
PROCEDURE_RISK_SCORES: dict[str, float] = {
    "LAP001": 0.15, "LAP002": 0.15,
    "CAR001": 0.35,
    "ORT001": 0.25, "ORT002": 0.30,
    "MAT001": 0.10,
    "NEU001": 0.40,
    "URO001": 0.20,
    "GEN001": 0.12, "GEN002": 0.12,
    "COS001": 0.90, "DEN001": 0.70, "EXP001": 0.95,
}
DEFAULT_PROCEDURE_RISK = 0.20

# Procedure typical amounts (used for normalisation only, not for audit).
PROCEDURE_TYPICAL_AMOUNTS: dict[str, float] = {
    "LAP001": 120_000, "LAP002": 100_000,
    "CAR001": 250_000,
    "ORT001": 200_000, "ORT002": 280_000,
    "MAT001":  50_000,
    "NEU001": 180_000,
    "URO001": 100_000,
    "GEN001":  80_000, "GEN002":  60_000,
    "COS001":  80_000, "DEN001":  25_000, "EXP001": 200_000,
}
DEFAULT_TYPICAL = 150_000.0


def _generate_training_data(n: int = 3000, seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """
    Generate synthetic labelled training data.
    Labels are probabilistic (not deterministic) to simulate real-world noise.
    Seed is fixed for reproducibility.
    """
    rng = np.random.default_rng(seed=seed)

    amounts      = rng.lognormal(mean=11.5, sigma=0.8, size=n).clip(5_000, 500_000)
    claim_counts = rng.integers(0, 15, size=n).astype(float)
    hosp_freqs   = rng.beta(2, 5, size=n)
    days_last    = rng.integers(1, 365, size=n).astype(float)

    proc_risk_values  = list(PROCEDURE_RISK_SCORES.values())
    proc_typical_vals = list(PROCEDURE_TYPICAL_AMOUNTS.values())
    proc_risks  = rng.choice(proc_risk_values,  size=n)
    typ_amounts = rng.choice(proc_typical_vals, size=n).astype(float)

    amt_vs_norm = (amounts - typ_amounts) / (typ_amounts + 1)
    amt_zscore  = (amounts - POPULATION_MEAN) / (POPULATION_STD + 1)
    is_high     = (amounts > 300_000).astype(float)

    X = np.column_stack([
        np.clip(amounts / 500_000, 0.0, 1.0),
        np.clip(claim_counts / 15.0, 0.0, 1.0),
        hosp_freqs,
        np.clip(amt_vs_norm, -1.0, 3.0),
        np.clip(days_last / 365.0, 0.0, 1.0),
        is_high,
        proc_risks,
        np.clip(amt_zscore, -3.0, 3.0),
    ])

    # Fraud probability surface — additive risk factors
    fp = np.zeros(n)
    fp += 0.35 * (amounts > 400_000)
    fp += 0.20 * (amounts > 300_000)
    fp += 0.25 * (claim_counts > 8)
    fp += 0.15 * (claim_counts > 5)
    fp += 0.20 * (hosp_freqs > 0.7)
    fp += 0.20 * (days_last < 30)
    fp += 0.40 * (proc_risks > 0.7)
    fp += 0.20 * (proc_risks > 0.4)
    fp += 0.30 * (amt_vs_norm > 1.5)
    fp += 0.15 * (amt_vs_norm > 0.8)
    fp = fp.clip(0.0, 1.0)

    y = rng.binomial(1, fp).astype(int)
    return X, y


def train(output_dir: str = "models", seed: int = 42, n_rows: int = 3000) -> dict:
    """
    Train XGBoost model, fit StandardScaler, persist both to output_dir.

    Returns metadata dict (also written to disk).
    Raises SystemExit if xgboost or sklearn unavailable.
    """
    try:
        import xgboost as xgb
        from sklearn.metrics import roc_auc_score
        from sklearn.model_selection import train_test_split
        from sklearn.preprocessing import StandardScaler
    except ImportError as e:
        print(f"[train_model] FATAL: missing dependency — {e}")
        sys.exit(1)

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    print(f"[train_model] generating {n_rows} training rows (seed={seed}) ...")
    X, y = _generate_training_data(n=n_rows, seed=seed)
    fraud_rate = y.mean()
    print(f"[train_model] fraud rate in training data: {fraud_rate:.1%}")

    X_tr, X_val, y_tr, y_val = train_test_split(X, y, test_size=0.2, random_state=seed)

    scaler = StandardScaler()
    X_tr_sc  = scaler.fit_transform(X_tr)
    X_val_sc = scaler.transform(X_val)

    # Store scaler statistics for inference-time normalisation
    feature_mean = scaler.mean_.tolist()
    feature_std  = scaler.scale_.tolist()

    scale_pos_weight = float((y_tr == 0).sum()) / max(float((y_tr == 1).sum()), 1.0)

    model = xgb.XGBClassifier(
        n_estimators=200,
        max_depth=5,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        scale_pos_weight=scale_pos_weight,
        eval_metric="auc",
        random_state=seed,
        tree_method="hist",   # Apple Silicon / ARM64 compatible
        device="cpu",
    )
    model.fit(X_tr_sc, y_tr, eval_set=[(X_val_sc, y_val)], verbose=False)

    val_proba = model.predict_proba(X_val_sc)[:, 1]
    val_auc   = roc_auc_score(y_val, val_proba)
    print(f"[train_model] validation AUC: {val_auc:.4f}")

    # Persist model — XGBoost native JSON, no pickle
    model_path = out / "fraud_model_v1.json"
    model.save_model(str(model_path))
    print(f"[train_model] model saved → {model_path}")

    # Persist metadata — everything inference needs to reproduce features
    metadata = {
        "model_version":        MODEL_VERSION,
        "trained_at":           datetime.now(timezone.utc).isoformat(),
        "training_seed":        seed,
        "training_rows":        n_rows,
        "validation_auc":       round(val_auc, 4),
        "fraud_rate":           round(float(fraud_rate), 4),
        "scale_pos_weight":     round(scale_pos_weight, 4),
        "feature_names":        FEATURE_NAMES,
        "feature_mean":         feature_mean,
        "feature_std":          feature_std,
        "population_mean":      POPULATION_MEAN,
        "population_std":       POPULATION_STD,
        "procedure_risk_scores": PROCEDURE_RISK_SCORES,
        "procedure_typical_amounts": PROCEDURE_TYPICAL_AMOUNTS,
        "default_procedure_risk":    DEFAULT_PROCEDURE_RISK,
        "default_typical":           DEFAULT_TYPICAL,
        "xgboost_params": {
            "n_estimators": 200, "max_depth": 5, "learning_rate": 0.05,
            "subsample": 0.8, "colsample_bytree": 0.8, "tree_method": "hist",
        },
    }

    meta_path = out / "fraud_model_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2))
    print(f"[train_model] metadata saved → {meta_path}")

    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train AutonomousClaim fraud XGBoost model")
    parser.add_argument("--output-dir", default="models", help="Directory for model artifacts")
    parser.add_argument("--seed",       type=int, default=42, help="Random seed")
    parser.add_argument("--rows",       type=int, default=3000, help="Training rows")
    args = parser.parse_args()

    meta = train(output_dir=args.output_dir, seed=args.seed, n_rows=args.rows)
    print(f"[train_model] done — AUC={meta['validation_auc']}")
