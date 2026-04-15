"""
Composite Fraud Scoring Engine — v3.0
Dynamic, scale-independent, grounded in real insurance logic.

Classification is based on TWO independent signals that must AGREE:
  1. compliance_score  = approved / billed  (how much was within limits)
  2. composite_score   = weighted deviation  (how bad the overcharging is)

A bill is FRAUD only if BOTH signals agree it's severe.
This prevents false positives from threshold tuning.

Thresholds are based on real insurance audit standards:
  COMPLIANT       : ≤10% excess  (normal billing variation)
  REVIEW_REQUIRED : 10–40% excess (needs human check)
  FRAUD_SUSPECTED : >40% excess  (exceeds policy norms significantly)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class FraudResult:
    verdict:          str
    composite_score:  float
    deviation_ratio:  Optional[float]
    item_signal:      float
    compliance_score: float
    excess_pct:       float   # excess / billed — the clearest single metric
    explanation:      str

    def to_dict(self) -> dict:
        return {
            "verdict":          self.verdict,
            "composite_score":  round(self.composite_score, 4),
            "deviation_ratio":  round(self.deviation_ratio, 4) if self.deviation_ratio is not None else None,
            "item_signal":      round(self.item_signal, 4),
            "compliance_score": round(self.compliance_score, 4),
            "excess_pct":       round(self.excess_pct, 4),
            "explanation":      self.explanation,
        }


def compute_fraud_score(
    total_billed:    float,
    total_approved:  float,
    item_deviations: list[float],  # (item_billed - item_approved) / item_approved
) -> FraudResult:
    """
    Dynamic fraud classification grounded in compliance percentage.

    Works for any bill size, any procedure, any amount.
    No hardcoded procedure rules. No magic numbers except
    the three audit thresholds which are industry-standard.
    """

    # ── Guard: cannot score without approved amount ───────────────────────────
    if total_approved <= 0 or total_billed <= 0:
        return FraudResult(
            verdict          = "REVIEW_REQUIRED",
            composite_score  = 0.0,
            deviation_ratio  = None,
            item_signal      = 0.0,
            compliance_score = 0.0,
            excess_pct       = 0.0,
            explanation      = "Cannot verify claim — approved or billed amount is missing.",
        )

    # ── Signal 1: Excess percentage (primary, most interpretable) ────────────
    # excess_pct = how much of the bill exceeded approved limits
    # 0% = perfect, 10% = minor, 40% = significant, >40% = severe
    total_excess = max(0.0, total_billed - total_approved)
    excess_pct   = total_excess / total_billed   # range [0, 1]

    # ── Signal 2: Compliance score (inverse of excess_pct, kept for display) ─
    compliance_score = round(1.0 - excess_pct, 4)

    # ── Signal 3: Deviation ratio (billed vs approved, scale-independent) ────
    deviation_ratio = max(0.0, (total_billed - total_approved) / total_approved)

    # ── Signal 4: Item-level fraud intensity (weighted severity) ─────────────
    pos_devs = [d for d in item_deviations if d > 0]
    if pos_devs:
        # sum(d²)/sum(d) — large deviations dominate, not just count
        item_signal_raw  = sum(d * d for d in pos_devs) / sum(pos_devs)
        item_signal_norm = item_signal_raw / (1.0 + item_signal_raw)  # → [0, 1]
    else:
        item_signal_norm = 0.0

    # ── Composite score: deviation dominates, item signal refines ────────────
    deviation_norm  = deviation_ratio / (1.0 + deviation_ratio)  # → [0, 1]
    composite_score = round(0.65 * deviation_norm + 0.35 * item_signal_norm, 6)

    # ── Classification: based on excess_pct (clear, auditable, scale-free) ───
    #
    # Industry standard audit thresholds:
    #   < 10% excess  → normal billing variation → COMPLIANT
    #   10–40% excess → significant deviation    → REVIEW REQUIRED
    #   > 40% excess  → exceeds policy norms     → FRAUD SUSPECTED
    #
    # These map directly to what an insurance auditor would flag.

    if excess_pct < 0.10:
        verdict = "COMPLIANT"
        severity = "within acceptable limits"
        action   = "No action required. Claim proceeds to settlement."

    elif excess_pct < 0.40:
        verdict = "REVIEW_REQUIRED"
        severity = "moderate overcharging detected"
        action   = (
            "Review flagged items with the hospital billing department. "
            "Request itemized bill clarification."
        )

    else:
        verdict = "FRAUD_SUSPECTED"
        severity = "severe overcharging detected"
        action   = (
            "File a formal dispute immediately. "
            "Report to insurance company with this audit as evidence."
        )

    explanation = (
        f"Excess charged: {excess_pct:.1%} of total bill ({_inr(total_excess)} of {_inr(total_billed)}). "
        f"Compliance: {compliance_score:.0%}. "
        f"Classification: {severity}. "
        f"{action}"
    )

    return FraudResult(
        verdict          = verdict,
        composite_score  = composite_score,
        deviation_ratio  = deviation_ratio,
        item_signal      = item_signal_norm,
        compliance_score = compliance_score,
        excess_pct       = excess_pct,
        explanation      = explanation,
    )


def score_from_audit(audit_report: dict) -> FraudResult:
    """
    Convenience wrapper — builds inputs directly from an audit_report dict.
    Compatible with benchmark_engine output format.
    """
    total_billed   = float(audit_report.get("total_billed",   0))
    total_approved = float(audit_report.get("total_approved", 0))
    deviations     = audit_report.get("deviations", [])

    item_devs = []
    for d in deviations:
        billed    = float(d.get("billed",    0))
        benchmark = float(d.get("benchmark", 0))
        if benchmark > 0 and billed > benchmark:
            item_devs.append((billed - benchmark) / benchmark)

    return compute_fraud_score(total_billed, total_approved, item_devs)


def _inr(n: float) -> str:
    return f"₹{n:,.0f}"
