"""
AutonomousClaim — Claim Assessment Report PDF Generator

Produces a professional, patient-facing PDF titled "Claim Assessment Report".
Tone: neutral, non-accusatory, explainable.

NEVER uses words: fraud, scam, suspicious, fake, intentional.
Uses: discrepancy, variation, review, assessment, documented amount.

Sections:
  1. Claim Summary
  2. Document Analysis
  3. Benchmark Comparison
  4. Discrepancy Analysis (if mismatch detected)
  5. Decision Summary
  6. Notes & Next Steps
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether,
)

# ── Design tokens ─────────────────────────────────────────────────────────────
C_NAVY   = colors.HexColor("#1e3a5f")
C_BLUE   = colors.HexColor("#2563a8")
C_GREEN  = colors.HexColor("#16a34a")
C_AMBER  = colors.HexColor("#d97706")
C_RED    = colors.HexColor("#dc2626")
C_SLATE  = colors.HexColor("#475569")
C_LIGHT  = colors.HexColor("#f8fafc")
C_BORDER = colors.HexColor("#e2e8f0")
C_WHITE  = colors.white


def _inr(n: float) -> str:
    return f"Rs. {n:,.0f}"


def _pct(n: float) -> str:
    return f"{n:.1%}"


def _status_color(verdict: str) -> colors.Color:
    if "COMPLIANT" in verdict or "APPROVED" in verdict:
        return C_GREEN
    if "REVIEW" in verdict or "PENDING" in verdict:
        return C_AMBER
    return C_RED


def _neutral_verdict(audit_decision: str, compliance_score: float, hard_stop: bool) -> tuple[str, str, colors.Color]:
    """
    Returns (status_label, patient_description, color).
    Uses neutral, non-accusatory language regardless of internal verdict.
    """
    if hard_stop:
        return (
            "Pending Review",
            "Your claim has been referred for additional review. "
            "Our team will contact you within 3–5 business days with an update.",
            C_AMBER,
        )
    if audit_decision == "COMPLIANT" or compliance_score >= 0.90:
        return (
            "Approved",
            "All documented charges are within approved insurance limits. "
            "Your claim will proceed to settlement.",
            C_GREEN,
        )
    if compliance_score >= 0.60:
        return (
            "Pending Review",
            "Some charges require additional verification against approved rates. "
            "We recommend reviewing the itemized bill with the hospital billing department.",
            C_AMBER,
        )
    return (
        "Pending Review",
        "The documented charges contain items that require further assessment. "
        "A detailed review is in progress. You may file a clarification request using the app.",
        C_AMBER,
    )


def generate_claim_report(
    claim_id:         str,
    audit_report:     dict,
    extracted:        dict,
    claim_meta:       dict,
    mismatch_result:  Optional[dict] = None,
    ocr_confidence:   float = 0.0,
) -> bytes:
    """
    Generate Claim Assessment Report PDF.

    Args:
        claim_id:        UUID of the claim
        audit_report:    Output of run_benchmark_comparison()
        extracted:       Merged OCR-extracted fields
        claim_meta:      {patient_id, hospital_id, procedure_code, amount}
        mismatch_result: Output of validate_amounts().to_dict() (optional)
        ocr_confidence:  Overall OCR confidence score 0–1

    Returns:
        Raw PDF bytes
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=20*mm, rightMargin=20*mm,
        topMargin=15*mm, bottomMargin=20*mm,
    )

    styles = getSampleStyleSheet()

    def sty(name, **kw):
        return ParagraphStyle(name, parent=styles["Normal"], **kw)

    TITLE  = sty("T",  fontSize=22, fontName="Helvetica-Bold", textColor=C_NAVY,  spaceAfter=2)
    SUBTITLE= sty("ST",fontSize=11, textColor=C_SLATE,          spaceAfter=10)
    H2     = sty("H2", fontSize=12, fontName="Helvetica-Bold",  textColor=C_NAVY,  spaceBefore=10, spaceAfter=5)
    BODY   = sty("B",  fontSize=10, textColor=C_SLATE,          leading=15,        spaceAfter=4)
    BOLD   = sty("BO", fontSize=10, fontName="Helvetica-Bold",  textColor=C_NAVY,  leading=15)
    SMALL  = sty("S",  fontSize=8,  textColor=C_SLATE,          leading=12)
    NOTE   = sty("N",  fontSize=9,  textColor=C_SLATE,          leading=14, leftIndent=5)

    def hr():
        return HRFlowable(width="100%", thickness=0.5, color=C_BORDER, spaceAfter=6, spaceBefore=4)

    def sp(h=4):
        return Spacer(1, h * mm)

    def kv_table(rows: list[tuple[str, str]], col_widths=None) -> Table:
        col_widths = col_widths or [70*mm, 95*mm]
        data = [[Paragraph(k, BOLD), Paragraph(v, BODY)] for k, v in rows]
        t = Table(data, colWidths=col_widths)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, -1), C_LIGHT),
            ("GRID",       (0, 0), (-1, -1), 0.3, C_BORDER),
            ("VALIGN",     (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING",   (0, 0), (-1, -1), 8),
        ]))
        return t

    def section_header(title: str) -> list:
        return [
            sp(3),
            Paragraph(title, H2),
            hr(),
        ]

    # ── Unpack data ───────────────────────────────────────────────────────────
    total_billed     = float(audit_report.get("total_billed",     0))
    total_approved   = float(audit_report.get("total_approved",   0))
    total_excess     = float(audit_report.get("total_excess",     0))
    compliance_score = float(audit_report.get("compliance_score", 1.0))
    audit_decision   = audit_report.get("audit_decision", "COMPLIANT")
    deviations       = audit_report.get("deviations", [])
    benchmark_total  = sum(d.get("benchmark", 0) for d in deviations) or total_approved

    submitted_amount = float(claim_meta.get("amount", total_billed))
    ocr_amount       = float(extracted.get("total_amount") or total_billed)
    patient_name     = (extracted.get("patient_name") or claim_meta.get("patient_id", "—")).title()
    hospital_name    = extracted.get("hospital_name") or claim_meta.get("hospital_id", "—")
    procedure        = (extracted.get("procedure") or
                        extracted.get("diagnosis") or
                        claim_meta.get("procedure_code", "—"))
    bill_date        = extracted.get("date") or claim_meta.get("created_at", "—")

    hard_stop     = bool(mismatch_result and mismatch_result.get("hard_stop"))
    mismatch_type = (mismatch_result or {}).get("mismatch_type", "MATCH")
    mm_diff       = float((mismatch_result or {}).get("difference", 0))
    mm_pct        = float((mismatch_result or {}).get("percentage_diff", 0))
    patient_mm_msg= (mismatch_result or {}).get("patient_message", "")

    status_label, status_desc, status_color = _neutral_verdict(
        audit_decision, compliance_score, hard_stop
    )
    payout = total_approved if not hard_stop else 0.0
    patient_responsibility = max(0.0, total_billed - payout)

    generated_at = datetime.now(timezone.utc).strftime("%d %B %Y, %H:%M UTC")

    # ── Build story ───────────────────────────────────────────────────────────
    story = []

    # ── Header ────────────────────────────────────────────────────────────────
    header_data = [[
        Paragraph("AutonomousClaim", sty("logo", fontSize=14, fontName="Helvetica-Bold", textColor=C_BLUE)),
        Paragraph(f"Generated: {generated_at}", sty("gen", fontSize=8, textColor=C_SLATE, alignment=2)),
    ]]
    header_t = Table(header_data, colWidths=[95*mm, 75*mm])
    header_t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, C_NAVY),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(header_t)
    story.append(sp(4))

    story.append(Paragraph("Claim Assessment Report", TITLE))
    story.append(Paragraph(
        "This report summarises the assessment of your insurance claim against approved policy benchmarks. "
        "Please retain this document for your records.",
        SUBTITLE,
    ))

    # ── Status badge ──────────────────────────────────────────────────────────
    badge_data = [[
        Paragraph("Assessment Status", sty("bl", fontSize=10, fontName="Helvetica-Bold", textColor=C_WHITE)),
        Paragraph(status_label, sty("bv", fontSize=12, fontName="Helvetica-Bold", textColor=C_WHITE, alignment=2)),
    ]]
    badge_t = Table(badge_data, colWidths=[100*mm, 70*mm])
    badge_t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), status_color),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",    (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING",   (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ("ROUNDEDCORNERS", [4]),
    ]))
    story.append(badge_t)
    story.append(sp(2))
    story.append(Paragraph(status_desc, NOTE))

    # ── Section 1: Claim Summary ───────────────────────────────────────────────
    story += section_header("1. Claim Summary")
    story.append(kv_table([
        ("Claim Reference",   claim_id[:8].upper() + "..." + claim_id[-4:].upper()),
        ("Patient Name",      patient_name),
        ("Hospital",          hospital_name),
        ("Procedure",         procedure),
        ("Bill Date",         str(bill_date)),
        ("Submitted Amount",  _inr(submitted_amount)),
        ("Documented Amount", _inr(ocr_amount) + (" (from uploaded bill)" if ocr_amount > 0 else " (not extracted)")),
    ]))

    # ── Section 2: Document Analysis ──────────────────────────────────────────
    story += section_header("2. Document Analysis")
    conf_label = (
        "High" if ocr_confidence >= 0.75 else
        "Moderate" if ocr_confidence >= 0.50 else
        "Low — manual verification recommended"
    )
    extracted_items = []
    for field in ["patient_name", "hospital_name", "total_amount", "room_charges",
                  "doctor_fee", "ot_charges", "medicine_charges"]:
        v = extracted.get(field)
        if v:
            label = field.replace("_", " ").title()
            val   = _inr(float(v)) if field.endswith(("amount","charges","fee")) else str(v)
            extracted_items.append((label, val))

    story.append(kv_table([
        ("Source",            "Uploaded hospital bill (PDF)"),
        ("OCR Confidence",    f"{ocr_confidence:.0%} ({conf_label})"),
        ("Fields Extracted",  str(len(extracted_items))),
    ] + extracted_items))

    # ── Section 3: Benchmark Comparison (only shown when pipeline completed) ──
    if hard_stop:
        story += section_header("3. Assessment Status")
        story.append(Paragraph(
            "Benchmark comparison and payout calculation have not been performed at this stage. "
            "These will be completed following the internal review of the identified discrepancy. "
            "You will receive an updated report once the review is finalised.",
            BODY,
        ))
        story.append(sp(2))
        story.append(kv_table([
            ("Review Reason",    "Amount variation identified between submitted and documented bill"),
            ("Current Status",   "Referred for internal review"),
            ("Next Step",        "Our team will contact you within 3–5 business days"),
        ]))
    elif deviations or total_billed > 0:
        story += section_header("3. Benchmark Comparison")
        story.append(Paragraph(
            "The following table compares the documented billing amounts against the approved "
            "insurance benchmark rates for this procedure.",
            BODY,
        ))
        story.append(sp(2))

    if not hard_stop and deviations:
        dev_header = ["Item", "Billed (Rs.)", "Approved (Rs.)", "Difference (Rs.)", "Status"]
        dev_rows   = []
        for d in deviations:
            item   = d.get("item", "").replace("_", " ").title()
            billed = f"{d.get('billed', 0):,.0f}"
            appr   = f"{d.get('benchmark', 0):,.0f}"
            diff   = d.get("excess", 0)
            diff_s = f"+{diff:,.0f}" if diff > 0 else "—"
            status = "Within Limit" if not d.get("flagged") else "Exceeds Limit"
            dev_rows.append([item, billed, appr, diff_s, status])

        dev_data = [dev_header] + dev_rows + [
            ["TOTAL", f"{total_billed:,.0f}", f"{total_approved:,.0f}",
             f"+{total_excess:,.0f}" if total_excess > 0 else "—",
             f"Compliance: {compliance_score:.0%}"]
        ]
        dev_t = Table(dev_data, colWidths=[55*mm, 28*mm, 33*mm, 33*mm, 25*mm])
        dev_t.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, 0),  C_NAVY),
            ("TEXTCOLOR",     (0, 0), (-1, 0),  C_WHITE),
            ("FONTNAME",      (0, 0), (-1, 0),  "Helvetica-Bold"),
            ("FONTSIZE",      (0, 0), (-1, -1), 8.5),
            ("GRID",          (0, 0), (-1, -1), 0.3, C_BORDER),
            ("BACKGROUND",    (0, -1), (-1, -1), C_LIGHT),
            ("FONTNAME",      (0, -1), (-1, -1), "Helvetica-Bold"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [C_WHITE, colors.HexColor("#f4f6fa")]),
            ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING",    (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ]))
        story.append(dev_t)
    elif not hard_stop:
        story.append(kv_table([
            ("Total Billed",   _inr(total_billed)),
            ("Benchmark Total",_inr(benchmark_total)),
            ("Approved Amount",_inr(total_approved)),
            ("Excess Amount",  _inr(total_excess)),
            ("Compliance",     f"{compliance_score:.0%}"),
        ]))

    # ── Section 4: Discrepancy Analysis ──────────────────────────────────────
    if mismatch_result and mismatch_type not in ("MATCH", None):
        story += section_header("4. Discrepancy Analysis")
        story.append(Paragraph(
            "A discrepancy was identified between the submitted claim amount and the amount "
            "documented in the uploaded hospital bill. The details are provided below for transparency.",
            BODY,
        ))
        story.append(sp(2))

        mismatch_label = {
            "INTENTIONAL_INFLATION_DETECTED":      "Amount Variation — Submitted Exceeds Document",
            "EXTREME_UNDERBILLING_TYPO_SUSPECTED": "Amount Variation — Significant Under-Declaration",
            "MILD_UNDERBILLING":                   "Minor Variation — Within Acceptable Range",
        }.get(mismatch_type, "Amount Variation Detected")

        story.append(kv_table([
            ("Variation Type",       mismatch_label),
            ("Submitted Amount",     _inr(submitted_amount)),
            ("Documented Amount",    _inr(ocr_amount) + " (from uploaded PDF)"),
            ("Difference",           _inr(abs(mm_diff)) + (" (submitted higher)" if mm_diff > 0 else " (submitted lower)")),
            ("Percentage Variation", _pct(mm_pct)),
            ("Processing Decision",  "Referred for internal review" if hard_stop else "Continued with documented amount"),
        ]))
        story.append(sp(2))
        if patient_mm_msg:
            story.append(Paragraph(patient_mm_msg, NOTE))

    # ── Section 5: Decision Summary ───────────────────────────────────────────
    story += section_header("5. Decision Summary")
    if hard_stop:
        story.append(kv_table([
            ("Assessment Outcome",  "Pending Internal Review"),
            ("Approved Amount",     "Not calculated — pending review"),
            ("Patient Responsibility", "Not calculated — pending review"),
            ("Settlement Basis",    "Settlement will follow internal review and documentation verification"),
        ]))
    else:
        story.append(kv_table([
            ("Assessment Outcome",       status_label),
            ("Approved Amount",          _inr(payout)),
            ("Patient Responsibility",   _inr(patient_responsibility)),
            ("Benchmark Total",          _inr(benchmark_total)),
            ("Excess over Benchmark",    _inr(total_excess) if total_excess > 0 else "None"),
            ("Policy Maximum Applied",   "Rs. 5,00,000"),
            ("Settlement Basis",         "Documented billing amounts and approved policy benchmarks"),
        ]))

    # ── Section 6: Notes & Next Steps ─────────────────────────────────────────
    story += section_header("6. Notes & Next Steps")

    notes = []
    if hard_stop:
        notes.append("Your claim has been referred for internal review. No settlement will be processed until the review is complete.")
        notes.append("Our team will contact you within 3–5 business days. No action is required from your side at this stage.")
        notes.append("Final settlement will be based on documented billing amounts and applicable policy terms.")
    elif audit_decision == "COMPLIANT":
        notes.append("No action is required. Your claim will proceed to settlement automatically.")
        notes.append("Keep this report and your original hospital bills for your records.")
    else:
        notes.append("We recommend contacting the hospital billing department to request an itemized bill.")
        notes.append("You may use the dispute feature in the app to generate a formal clarification request.")
        notes.append("If unresolved within 15 days, you may escalate to your insurance company.")

    notes.append(
        "Settlement amounts are determined by the minimum of: documented billed amount, "
        "approved benchmark rates, and applicable policy maximum (Rs. 5,00,000)."
    )

    for note in notes:
        story.append(Paragraph(f"\u2022 {note}", NOTE))
        story.append(sp(1))

    # ── Legal footer ──────────────────────────────────────────────────────────
    story.append(sp(6))
    story.append(hr())
    footer_text = (
        f"<b>Report ID:</b> {claim_id}  &nbsp;&nbsp;  "
        f"<b>Generated:</b> {generated_at}  &nbsp;&nbsp;  "
        f"<b>System:</b> AutonomousClaim v5.0  &nbsp;&nbsp;  "
        f"<b>Audit Version:</b> v5.0"
    )
    story.append(Paragraph(footer_text, SMALL))
    story.append(sp(2))
    story.append(Paragraph(
        "This report is generated by the AutonomousClaim AI-assisted assessment system based on "
        "predefined insurance benchmarks. It is intended for informational purposes and does not "
        "constitute a final insurance determination. All comparisons are made against contractually "
        "agreed approved benchmarks. This document is computer-generated and does not require a "
        "signature to be valid.",
        SMALL,
    ))

    doc.build(story)
    return buf.getvalue()
