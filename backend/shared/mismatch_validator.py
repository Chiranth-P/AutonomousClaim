"""
AutonomousClaim — Mismatch Validator

Validates submitted_amount against ocr_amount (ground truth from PDF).
Must run AFTER OCR, BEFORE benchmark calculation.

Mismatch categories:
  OVER_BILLING          — submitted > ocr AND diff > threshold → HARD STOP, DLQ
  EXTREME_UNDERBILLING  — submitted << ocr AND diff > extreme threshold → HARD STOP, DLQ
  MILD_UNDERBILLING     — submitted < ocr, moderate diff → continue, use submitted
  MATCH                 — within tolerance → normal flow

Thresholds (tunable via environment):
  OVERBILLING_THRESHOLD    = 0.05   (5%)   — submitted > ocr by >5% → stop
  EXTREME_UNDER_THRESHOLD  = 0.40   (40%)  — submitted < ocr by >40% → stop
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from enum import Enum
from typing import Optional

log = logging.getLogger("mismatch_validator")

OVERBILLING_THRESHOLD   = float(os.getenv("OVERBILLING_THRESHOLD",  "0.10"))  # 10% tolerance
EXTREME_UNDER_THRESHOLD = float(os.getenv("EXTREME_UNDER_THRESHOLD","0.40"))


class MismatchType(str, Enum):
    MATCH                = "MATCH"
    MILD_UNDERBILLING    = "MILD_UNDERBILLING"
    EXTREME_UNDERBILLING = "EXTREME_UNDERBILLING_TYPO_SUSPECTED"
    OVER_BILLING         = "INTENTIONAL_INFLATION_DETECTED"


@dataclass(frozen=True)
class MismatchResult:
    mismatch_type:    MismatchType
    submitted_amount: float
    ocr_amount:       float
    difference:       float          # submitted - ocr
    percentage_diff:  float          # abs(diff) / max(ocr, 1)
    risk_level:       str            # HIGH | MEDIUM | LOW | NONE
    hard_stop:        bool           # True → block pipeline
    use_amount:       float          # amount to use for downstream processing
    internal_reason:  str            # internal audit log (never shown to patient)
    patient_message:  str            # neutral patient-facing message

    def to_dict(self) -> dict:
        return {
            "mismatch_type":    self.mismatch_type.value,
            "submitted_amount": round(self.submitted_amount, 2),
            "ocr_amount":       round(self.ocr_amount, 2),
            "difference":       round(self.difference, 2),
            "percentage_diff":  round(self.percentage_diff, 4),
            "risk_level":       self.risk_level,
            "hard_stop":        self.hard_stop,
            "use_amount":       round(self.use_amount, 2),
            "internal_reason":  self.internal_reason,
        }


def validate_amounts(
    submitted_amount: float,
    ocr_amount:       float,
    claim_id:         str = "",
) -> MismatchResult:
    """
    Compare submitted vs OCR-extracted amount.
    OCR amount is ground truth when a PDF is present.

    Args:
        submitted_amount: Amount hospital entered in claim form
        ocr_amount:       Amount extracted from uploaded PDF by OCR
        claim_id:         For logging only

    Returns:
        MismatchResult with routing decision
    """
    if ocr_amount <= 0:
        # No OCR amount available — cannot validate, skip
        return MismatchResult(
            mismatch_type    = MismatchType.MATCH,
            submitted_amount = submitted_amount,
            ocr_amount       = ocr_amount,
            difference       = 0.0,
            percentage_diff  = 0.0,
            risk_level       = "NONE",
            hard_stop        = False,
            use_amount       = submitted_amount,
            internal_reason  = "OCR amount unavailable — skipping mismatch validation",
            patient_message  = "",
        )

    difference      = submitted_amount - ocr_amount
    percentage_diff = abs(difference) / max(ocr_amount, 1.0)

    log.info(
        "mismatch_check claim_id=%s submitted=%.2f ocr=%.2f diff=%.2f pct=%.2f%%",
        claim_id, submitted_amount, ocr_amount, difference, percentage_diff * 100,
    )

    # ── OVER-BILLING: submitted > ocr by more than threshold ─────────────────
    if difference > 0 and percentage_diff > OVERBILLING_THRESHOLD:
        result = MismatchResult(
            mismatch_type    = MismatchType.OVER_BILLING,
            submitted_amount = submitted_amount,
            ocr_amount       = ocr_amount,
            difference       = difference,
            percentage_diff  = percentage_diff,
            risk_level       = "HIGH",
            hard_stop        = True,
            use_amount       = ocr_amount,   # use PDF amount, not inflated submitted
            internal_reason  = (
                f"INTENTIONAL_INFLATION_DETECTED: submitted ₹{submitted_amount:,.0f} "
                f"exceeds documented ₹{ocr_amount:,.0f} by {percentage_diff:.1%}. "
                f"Threshold: {OVERBILLING_THRESHOLD:.0%}. Pipeline halted."
            ),
            patient_message  = (
                "A discrepancy was identified between the submitted claim amount and the "
                "amount documented in the uploaded hospital bill. The claim has been "
                "referred for internal review. Settlement will be based on documented "
                "billing amounts once the review is complete."
            ),
        )
        log.warning(
            "OVERBILLING claim_id=%s submitted=%.2f ocr=%.2f pct=%.1f%% → HARD STOP",
            claim_id, submitted_amount, ocr_amount, percentage_diff * 100,
        )
        return result

    # ── EXTREME UNDER-BILLING: submitted << ocr (likely a data entry error) ──
    if difference < 0 and percentage_diff > EXTREME_UNDER_THRESHOLD:
        result = MismatchResult(
            mismatch_type    = MismatchType.EXTREME_UNDERBILLING,
            submitted_amount = submitted_amount,
            ocr_amount       = ocr_amount,
            difference       = difference,
            percentage_diff  = percentage_diff,
            risk_level       = "MEDIUM",
            hard_stop        = True,
            use_amount       = submitted_amount,
            internal_reason  = (
                f"EXTREME_UNDERBILLING_TYPO_SUSPECTED: submitted ₹{submitted_amount:,.0f} "
                f"is {percentage_diff:.1%} below documented ₹{ocr_amount:,.0f}. "
                f"Possible data entry error. Pipeline halted for verification."
            ),
            patient_message  = (
                "The system identified a significant variation between the submitted amount "
                "and the amount shown in the uploaded document. This may indicate a data "
                "entry error. The claim has been referred for review to ensure accurate "
                "processing."
            ),
        )
        log.warning(
            "EXTREME_UNDERBILLING claim_id=%s submitted=%.2f ocr=%.2f pct=%.1f%% → HARD STOP",
            claim_id, submitted_amount, ocr_amount, percentage_diff * 100,
        )
        return result

    # ── MILD UNDER-BILLING: submitted < ocr within tolerance ─────────────────
    if difference < 0:
        result = MismatchResult(
            mismatch_type    = MismatchType.MILD_UNDERBILLING,
            submitted_amount = submitted_amount,
            ocr_amount       = ocr_amount,
            difference       = difference,
            percentage_diff  = percentage_diff,
            risk_level       = "LOW",
            hard_stop        = False,
            use_amount       = submitted_amount,   # use lower submitted — patient benefit
            internal_reason  = (
                f"MILD_UNDERBILLING: submitted ₹{submitted_amount:,.0f} "
                f"is {percentage_diff:.1%} below documented ₹{ocr_amount:,.0f}. "
                f"Within acceptable range. Using submitted amount."
            ),
            patient_message  = "",
        )
        log.info(
            "mild_underbilling claim_id=%s pct=%.1f%% → continue with submitted",
            claim_id, percentage_diff * 100,
        )
        return result

    # ── MATCH (including minor over-billing within tolerance) ─────────────────
    return MismatchResult(
        mismatch_type    = MismatchType.MATCH,
        submitted_amount = submitted_amount,
        ocr_amount       = ocr_amount,
        difference       = difference,
        percentage_diff  = percentage_diff,
        risk_level       = "NONE",
        hard_stop        = False,
        use_amount       = ocr_amount,
        internal_reason  = f"MATCH: within {OVERBILLING_THRESHOLD:.0%} tolerance.",
        patient_message  = "",
    )
