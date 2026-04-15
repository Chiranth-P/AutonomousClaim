#!/usr/bin/env python3
"""
AutonomousClaim — Evaluation Script

Evaluates all AI components independently:

1. OCR Accuracy
   - Generates documents at each difficulty level
   - Runs Tesseract extraction
   - Measures field extraction rate vs ground truth

2. ML Model Quality (Fraud Detection)
   - Trains on synthetic data
   - Reports: AUC, precision, recall, F1 on held-out test set
   - Shows feature importance ranking

3. Policy ML Model (Tier 2)
   - Trains on synthetic policy data
   - Reports: accuracy, confusion matrix

4. RAG Retrieval Quality
   - Queries Qdrant with sample claim contexts
   - Reports: top-k recall, average relevance score

5. End-to-End Decision Quality
   - Runs 20 synthetic claims through the full pipeline
   - Reports: approval rate, manual review rate, rejection rate

Usage:
  python3 eval.py [--component all|ocr|fraud|policy|rag]
  python3 eval.py --component ocr
  python3 eval.py --component fraud
"""
from __future__ import annotations

import argparse
import json
import sys
import time

import numpy as np

LINE = "─" * 60


def section(title: str):
    print(f"\n{LINE}")
    print(f"  {title}")
    print(LINE)


# ── 1. OCR Evaluation ─────────────────────────────────────────────────────────

def eval_ocr():
    section("OCR ACCURACY EVALUATION")
    try:
        import pytesseract
        from PIL import Image
        import io, re
        from shared.document_generator import (
            generate_hospital_bill, generate_discharge_summary, generate_aadhaar,
        )
        from agents.document_agent.main import _preprocess_for_ocr, _run_tesseract, _extract_structured_data
    except ImportError as e:
        print(f"  ⚠ Import error: {e}")
        print("  Running without Tesseract — showing generator output only")
        _eval_generator_only()
        return

    results = []
    for difficulty in ["easy", "medium", "hard"]:
        for doc_fn, schema_key_map in [
            (lambda d=difficulty: generate_hospital_bill(difficulty=d),
             {"hospital_name": "hospital_name", "total_amount": "total_amount"}),
            (lambda d=difficulty: generate_discharge_summary(difficulty=d),
             {"patient_name": "patient_name", "diagnosis": "diagnosis"}),
        ]:
            img_bytes, schema = doc_fn()
            preprocessed = _preprocess_for_ocr(img_bytes)
            if not preprocessed:
                continue
            t0 = time.monotonic()
            ocr_text  = _run_tesseract(preprocessed)
            latency   = (time.monotonic() - t0) * 1000
            extracted = _extract_structured_data({"doc": ocr_text}, schema)

            correct = 0
            total   = len(schema_key_map)
            for ground_key, extract_key in schema_key_map.items():
                gt  = str(schema.get(ground_key, "")).lower().strip()
                got = str(extracted.get(extract_key, "")).lower().strip()
                if gt and got and (gt[:6] in got or got[:6] in gt):
                    correct += 1

            extraction_rate = correct / total
            results.append({
                "difficulty": difficulty,
                "extraction_rate": extraction_rate,
                "ocr_confidence": extracted.get("ocr_confidence", 0),
                "latency_ms": round(latency, 1),
            })

    if results:
        print(f"\n  {'Difficulty':<12} {'Field Accuracy':<18} {'OCR Confidence':<18} {'Latency (ms)'}")
        print(f"  {'─'*12} {'─'*16} {'─'*16} {'─'*12}")
        by_diff = {}
        for r in results:
            d = r["difficulty"]
            by_diff.setdefault(d, []).append(r)
        for diff in ["easy", "medium", "hard"]:
            if diff in by_diff:
                rs = by_diff[diff]
                avg_acc  = np.mean([r["extraction_rate"] for r in rs])
                avg_conf = np.mean([r["ocr_confidence"] for r in rs])
                avg_lat  = np.mean([r["latency_ms"] for r in rs])
                bar_acc  = "█" * int(avg_acc * 20) + "░" * (20 - int(avg_acc * 20))
                print(f"  {diff:<12} {bar_acc} {avg_acc:.0%}     {avg_conf:.2f}             {avg_lat:.0f}ms")

        overall = np.mean([r["extraction_rate"] for r in results])
        print(f"\n  Overall field extraction rate: {overall:.1%}")
        if overall >= 0.8:
            print("  ✅ OCR quality: GOOD (>= 80% field accuracy)")
        elif overall >= 0.6:
            print("  ⚠️  OCR quality: ACCEPTABLE (>= 60%)")
        else:
            print("  ❌ OCR quality: NEEDS IMPROVEMENT")
    else:
        print("  No results generated")


def _eval_generator_only():
    """Show document generation works even without Tesseract."""
    try:
        from shared.document_generator import generate_hospital_bill, generate_discharge_summary
        for diff in ["easy", "medium", "hard"]:
            img_bytes, schema = generate_hospital_bill(difficulty=diff)
            print(f"  {diff:8} | size={len(img_bytes):,} bytes | "
                  f"total=₹{schema['total_amount']:,} | "
                  f"hospital={schema['hospital_name']}")
        print("\n  ✅ Document generation: OK")
    except Exception as e:
        print(f"  ❌ Generator error: {e}")


# ── 2. Fraud ML Evaluation ────────────────────────────────────────────────────

def eval_fraud_ml():
    section("FRAUD ML MODEL EVALUATION")
    try:
        import xgboost as xgb
        from sklearn.preprocessing import StandardScaler
        from sklearn.model_selection import train_test_split
        from sklearn.metrics import (
            roc_auc_score, precision_score, recall_score, f1_score,
            classification_report,
        )
        from agents.fraud_agent.main import _generate_training_data, PROCEDURE_RISK
    except ImportError as e:
        print(f"  ❌ Import error: {e}")
        return

    print("  Training XGBoost on 3000-row synthetic dataset...")
    t0 = time.monotonic()
    X, y = _generate_training_data()
    train_time = (time.monotonic() - t0) * 1000

    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42)
    sc   = StandardScaler()
    X_tr = sc.fit_transform(X_tr)
    X_te = sc.transform(X_te)

    spw = (y_tr == 0).sum() / max((y_tr == 1).sum(), 1)
    m   = xgb.XGBClassifier(
        n_estimators=200, max_depth=5, learning_rate=0.05,
        subsample=0.8, colsample_bytree=0.8, scale_pos_weight=spw,
        use_label_encoder=False, eval_metric="auc",
        random_state=42, tree_method="hist",
    )
    t1 = time.monotonic()
    m.fit(X_tr, y_tr, verbose=False)
    fit_time = (time.monotonic() - t1) * 1000

    proba = m.predict_proba(X_te)[:, 1]
    pred  = (proba > 0.5).astype(int)

    auc  = roc_auc_score(y_te, proba)
    prec = precision_score(y_te, pred, zero_division=0)
    rec  = recall_score(y_te, pred, zero_division=0)
    f1   = f1_score(y_te, pred, zero_division=0)

    print(f"\n  Dataset:      {len(X)} samples | Fraud rate: {y.mean():.1%}")
    print(f"  Train time:   {fit_time:.0f}ms")
    print(f"\n  {'Metric':<16} {'Score':<10} {'Bar'}")
    print(f"  {'─'*16} {'─'*8} {'─'*20}")
    for name, val in [("AUC-ROC", auc), ("Precision", prec), ("Recall", rec), ("F1 Score", f1)]:
        bar = "█" * int(val * 20) + "░" * (20 - int(val * 20))
        status = "✅" if val >= 0.75 else "⚠️ " if val >= 0.60 else "❌"
        print(f"  {name:<16} {val:.3f}     {bar} {status}")

    print(f"\n  Top 5 Feature Importances:")
    feat_names = [
        "amount_normalized", "patient_claim_count", "hospital_freq",
        "amount_vs_norm", "days_since_last", "is_high_value",
        "procedure_risk", "amount_zscore",
    ]
    imps = sorted(zip(feat_names, m.feature_importances_), key=lambda x: -x[1])
    for name, imp in imps[:5]:
        bar = "█" * int(imp * 40)
        print(f"    {name:<25} {imp:.3f}  {bar}")

    print(f"\n  {'✅' if auc >= 0.75 else '❌'} Fraud model AUC: {auc:.3f} {'(GOOD)' if auc >= 0.75 else '(NEEDS IMPROVEMENT)'}")


# ── 3. Policy ML Evaluation ───────────────────────────────────────────────────

def eval_policy_ml():
    section("POLICY ML (TIER 2) EVALUATION")
    try:
        import xgboost as xgb
        from sklearn.model_selection import train_test_split
        from sklearn.metrics import accuracy_score
        from agents.policy_agent.main import _build_tier2, _tier2_prob, _policy_config, _load_config
    except ImportError as e:
        print(f"  ❌ Import error: {e}")
        return

    print("  Training Tier 2 policy model...")
    model, scaler = _build_tier2()
    if not model:
        print("  ❌ Model training failed")
        return

    # Test on known cases
    test_cases = [
        ("LAP001", 120_000, True,  "Laparoscopic - normal amount"),
        ("CAR001", 250_000, True,  "Cardiac - normal amount"),
        ("COS001", 80_000,  False, "Cosmetic - should reject"),
        ("GEN001", 200_000, True,  "General - at limit"),
        ("MAT001", 50_000,  True,  "Maternity - within limit"),
        ("NEU001", 400_000, False, "Neurology - over limit"),
        ("LAP001", 2_000,   False, "Below minimum amount"),
        ("ORT001", 380_000, True,  "Orthopedic - near limit"),
    ]

    print(f"\n  {'Procedure':<10} {'Amount':>12} {'Expected':<12} {'Model':<12} {'Result'}")
    print(f"  {'─'*9} {'─'*11} {'─'*10} {'─'*10} {'─'*8}")

    correct = 0
    for proc, amt, expected, desc in test_cases:
        # Build features manually for test
        from agents.policy_agent.main import CATEGORY_RISK
        cfg = _load_config()
        proc_data = cfg.get("procedures", {}).get(proc, {})
        category  = proc_data.get("category", "unknown")
        risk      = CATEGORY_RISK.get(category, 0.3)
        limit     = proc_data.get("max_amount", 300_000)

        feats = np.array([[
            amt / 500_000, risk, amt / max(limit, 1),
            1.0 if category == "excluded" else 0.0,
            1.0 if category == "cardiac"  else 0.0,
            1.0 if category == "maternity" else 0.0,
        ]])
        scaled = scaler.transform(feats)
        prob = float(model.predict_proba(scaled)[0][1])
        pred = prob > 0.5

        match = pred == expected
        correct += int(match)
        icon  = "✅" if match else "❌"
        print(f"  {proc:<10} ₹{amt:>10,} {'eligible' if expected else 'excluded':<12} "
              f"{prob:.2f} {'✅' if pred else '✗':<10} {icon}")

    acc = correct / len(test_cases)
    print(f"\n  Policy Tier 2 accuracy: {correct}/{len(test_cases)} = {acc:.0%} {'✅' if acc >= 0.75 else '❌'}")


# ── 4. RAG Evaluation ─────────────────────────────────────────────────────────

def eval_rag():
    section("RAG RETRIEVAL QUALITY EVALUATION")
    try:
        from shared.rag.pipeline import setup_rag, retrieve_relevant_clauses
    except ImportError as e:
        print(f"  ❌ Import error: {e}")
        return

    print("  Setting up RAG (Qdrant + embeddings)...")
    ok = setup_rag()
    if not ok:
        print("  ⚠ RAG setup failed (Qdrant may not be running)")
        print("  Run: docker compose up qdrant -d   then retry")
        return

    test_queries = [
        ("Laparoscopic surgery claim ₹120,000 — is it covered?",
         ["Clause 4.1", "Clause 4.3", "surgery", "hospitalization"]),
        ("Cosmetic rhinoplasty claim — is it covered?",
         ["Clause 9.1", "Clause 9.2", "excluded", "cosmetic"]),
        ("Cardiac catheterization ₹250,000 — coverage limits?",
         ["Clause 5.2", "cardiac", "4,50,000"]),
        ("Duplicate claim from same patient within 30 days?",
         ["Clause 11", "fraud", "duplicate"]),
        ("Maternity delivery — waiting period?",
         ["Clause 6.1", "270 days", "maternity"]),
    ]

    print(f"\n  {'Query (truncated)':<45} {'Chunks':<8} {'Top Score':<12} {'Keyword Match'}")
    print(f"  {'─'*44} {'─'*6} {'─'*10} {'─'*13}")

    scores = []
    for query, expected_keywords in test_queries:
        results = retrieve_relevant_clauses(query, top_k=4)
        if not results:
            print(f"  {query[:44]:<45} {'0':<8} {'—':<12} ❌")
            scores.append(0.0)
            continue

        top_score   = results[0]["score"] if results else 0
        all_text    = " ".join(r["text"].lower() for r in results)
        hits        = sum(1 for kw in expected_keywords if kw.lower() in all_text)
        keyword_acc = hits / len(expected_keywords)
        scores.append(keyword_acc)

        bar    = "█" * int(keyword_acc * 10) + "░" * (10 - int(keyword_acc * 10))
        icon   = "✅" if keyword_acc >= 0.5 else "❌"
        print(f"  {query[:44]:<45} {len(results):<8} {top_score:.3f}       {bar} {icon}")

    avg_score = np.mean(scores)
    print(f"\n  Average keyword recall: {avg_score:.1%}")
    print(f"  {'✅ RAG retrieval: GOOD' if avg_score >= 0.5 else '⚠️  RAG retrieval: PARTIAL'}")


# ── 5. End-to-End Decision Distribution ───────────────────────────────────────

def eval_decision_distribution():
    section("END-TO-END DECISION DISTRIBUTION")
    print("  Simulating 30 claims through the full decision pipeline...")

    try:
        from agents.policy_agent.main import _tier1, _load_config
        from agents.fraud_agent.main import _generate_training_data, PROCEDURE_RISK
        import xgboost as xgb
        from sklearn.preprocessing import StandardScaler
        from sklearn.model_selection import train_test_split
    except ImportError as e:
        print(f"  ❌ Import error: {e}")
        return

    # Train fraud model
    X, y = _generate_training_data()
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42)
    sc = StandardScaler()
    X_tr = sc.fit_transform(X_tr)
    spw  = (y_tr == 0).sum() / max((y_tr == 1).sum(), 1)
    m    = xgb.XGBClassifier(n_estimators=100, scale_pos_weight=spw,
                               use_label_encoder=False, eval_metric="auc",
                               random_state=42, tree_method="hist")
    m.fit(X_tr, y_tr, verbose=False)

    cfg   = _load_config()
    procs = ["LAP001","CAR001","ORT001","GEN001","GEN002","MAT001","NEU001","COS001"]
    rng   = np.random.default_rng(77)

    APPROVE_THRESHOLD       = 0.40
    MANUAL_REVIEW_THRESHOLD = 0.65

    decisions = {"APPROVED": 0, "MANUAL_REVIEW": 0, "REJECTED": 0}
    risk_levels = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}

    for _ in range(30):
        proc   = rng.choice(procs)
        amount = float(rng.lognormal(11.5, 0.8))

        # Tier 1
        t1 = _tier1(amount, proc)

        if not t1.get("escalate") and not t1.get("eligible"):
            decisions["REJECTED"] += 1
            risk_levels["LOW"] += 1
            continue

        # Fraud score
        proc_risk = PROCEDURE_RISK.get(proc, 0.2)
        feats = np.array([[
            amount / 500_000, 0.1, 0.1,
            (amount - 150_000) / 150_001, 0.5,
            1.0 if amount > 300_000 else 0.0,
            proc_risk, (amount - 150_000) / 120_001,
        ]])
        scaled = sc.transform(feats)
        fraud  = float(m.predict_proba(scaled)[0][1])

        # Decision weights
        amt_risk    = min(amount / 500_000, 1.0)
        composite   = 0.45 * fraud + 0.25 * amt_risk + 0.15 * 0.05 + 0.15 * 0.0

        if composite < APPROVE_THRESHOLD:
            decisions["APPROVED"] += 1
        elif composite > MANUAL_REVIEW_THRESHOLD:
            decisions["MANUAL_REVIEW"] += 1
        else:
            decisions["APPROVED"] += 1  # middle band low value → approve

        risk = "HIGH" if fraud > 0.65 else "MEDIUM" if fraud > 0.35 else "LOW"
        risk_levels[risk] += 1

    total = sum(decisions.values())
    print(f"\n  Decision Distribution (n={total}):")
    for dec, count in decisions.items():
        pct = count / total
        bar = "█" * int(pct * 30) + "░" * (30 - int(pct * 30))
        print(f"    {dec:<16} {bar} {count:>3} ({pct:.0%})")

    print(f"\n  Risk Distribution:")
    for lvl, count in risk_levels.items():
        pct = count / total
        bar = "█" * int(pct * 30)
        print(f"    {lvl:<12} {bar} {count:>3} ({pct:.0%})")

    approval_rate = decisions["APPROVED"] / total
    print(f"\n  Approval rate:     {approval_rate:.0%}")
    print(f"  Manual review rate: {decisions['MANUAL_REVIEW']/total:.0%}")
    print(f"  Rejection rate:     {decisions['REJECTED']/total:.0%}")

    if 0.50 <= approval_rate <= 0.90:
        print("\n  ✅ Decision distribution: REALISTIC")
    else:
        print("\n  ⚠️  Decision distribution: SKEWED — check thresholds")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AutonomousClaim Evaluation Suite")
    parser.add_argument("--component", default="all",
                        choices=["all", "ocr", "fraud", "policy", "rag", "decisions"])
    args = parser.parse_args()

    print("\n" + "═" * 60)
    print("  AutonomousClaim — AI Component Evaluation")
    print("═" * 60)

    # Add backend to path
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))

    if args.component in ("all", "ocr"):       eval_ocr()
    if args.component in ("all", "fraud"):     eval_fraud_ml()
    if args.component in ("all", "policy"):    eval_policy_ml()
    if args.component in ("all", "rag"):       eval_rag()
    if args.component in ("all", "decisions"): eval_decision_distribution()

    print(f"\n{'═'*60}")
    print("  Evaluation complete.")
    print("═" * 60 + "\n")


if __name__ == "__main__":
    main()
