"""
Audit PDF Generator — PDF-first audit report using reportlab.
Generates a structured, patient-friendly PDF from audit data.
"""
from __future__ import annotations
import io
from datetime import datetime
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether,
)

# ── Colours ───────────────────────────────────────────────────────────────────
C_DARK   = colors.HexColor("#1e293b")
C_BLUE   = colors.HexColor("#2563eb")
C_GREEN  = colors.HexColor("#16a34a")
C_RED    = colors.HexColor("#dc2626")
C_AMBER  = colors.HexColor("#d97706")
C_LIGHT  = colors.HexColor("#f8fafc")
C_BORDER = colors.HexColor("#e2e8f0")
C_WHITE  = colors.white


def _verdict(compliance_score: float, total_excess: float, audit_decision: str):
    """Derive verdict from compliance score — never trust stored string alone."""
    excess_pct = total_excess / (total_excess / (1 - compliance_score)) if compliance_score < 1.0 and total_excess > 0 else 0.0

    # Re-derive from compliance score (matches fraud_scoring.py thresholds)
    if compliance_score >= 0.90:
        verdict = "COMPLIANT"
    elif compliance_score >= 0.60:
        verdict = "REVIEW_REQUIRED"
    else:
        verdict = "FRAUD_SUSPECTED"

    if verdict == "COMPLIANT":
        return "COMPLIANT", C_GREEN, (
            "All charges are within the approved insurance limits. "
            "No action is required. Your claim will proceed for settlement."
        )
    elif verdict == "REVIEW_REQUIRED":
        return "REVIEW REQUIRED", C_AMBER, (
            "We recommend reviewing the flagged charges with the hospital billing department. "
            "You may file a dispute using the dispute letter available in the app. "
            "Keep all original bills and discharge documents."
        )
    else:
        return "FRAUD SUSPECTED", C_RED, (
            "We strongly recommend filing a formal dispute immediately. "
            "Multiple charges significantly exceed approved insurance limits. "
            "Consider escalating to IRDAI if the hospital does not respond within 15 days."
        )


def generate_audit_pdf(
    claim_id:       str,
    audit_report:   dict,
    extracted:      dict,
    claim_meta:     dict,
) -> bytes:
    """
    Generate a full structured audit PDF.
    Returns raw PDF bytes.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=20*mm, rightMargin=20*mm,
        topMargin=15*mm, bottomMargin=15*mm,
    )

    styles = getSampleStyleSheet()
    def sty(name, **kw):
        return ParagraphStyle(name, parent=styles["Normal"], **kw)

    H1    = sty("H1",  fontSize=20, fontName="Helvetica-Bold",  textColor=C_DARK,  spaceAfter=4)
    H2    = sty("H2",  fontSize=13, fontName="Helvetica-Bold",  textColor=C_BLUE,  spaceAfter=6, spaceBefore=10)
    BODY  = sty("B",   fontSize=10, textColor=C_DARK,           leading=15,        spaceAfter=4)
    SMALL = sty("S",   fontSize=8,  textColor=colors.HexColor("#64748b"), leading=12)
    BOLD  = sty("BO",  fontSize=10, fontName="Helvetica-Bold",  textColor=C_DARK,  leading=15)

    def hr(): return HRFlowable(width="100%", thickness=0.5, color=C_BORDER, spaceAfter=6, spaceBefore=6)
    def sp(h=4): return Spacer(1, h*mm)

    # ── Unpack data ───────────────────────────────────────────────────────────
    total_billed     = float(audit_report.get("total_billed",     0))
    total_approved   = float(audit_report.get("total_approved",   0))
    total_excess     = float(audit_report.get("total_excess",     0))
    compliance_score = float(audit_report.get("compliance_score", 1.0))
    deviations       = audit_report.get("deviations", [])
    audit_decision   = audit_report.get("audit_decision", "COMPLIANT")

    patient_name   = extracted.get("patient_name")  or claim_meta.get("patient_id",  "Unknown")
    hospital_name  = extracted.get("hospital_name") or claim_meta.get("hospital_id", "Unknown")
    procedure      = claim_meta.get("procedure_code", "—")
    bill_date      = extracted.get("date", "—")

    verdict_label, verdict_color, action_text = _verdict(compliance_score, total_excess, audit_decision)

    def inr(n): return f"\u20b9{float(n):,.0f}"

    story = []

    # ── 1. Header ─────────────────────────────────────────────────────────────
    story.append(Paragraph("AutonomousClaim", SMALL))
    story.append(Paragraph("INSURANCE BILLING AUDIT REPORT", H1))
    story.append(hr())

    meta_data = [
        ["Patient Name",  patient_name,         "Claim ID",    claim_id[:16] + "…"],
        ["Hospital",      hospital_name,         "Procedure",   procedure],
        ["Bill Date",     bill_date,             "Generated",   datetime.utcnow().strftime("%d %b %Y")],
    ]
    mt = Table(meta_data, colWidths=[35*mm, 60*mm, 30*mm, 55*mm])
    mt.setStyle(TableStyle([
        ("FONTNAME",  (0,0), (-1,-1), "Helvetica"),
        ("FONTSIZE",  (0,0), (-1,-1), 9),
        ("FONTNAME",  (0,0), (0,-1), "Helvetica-Bold"),
        ("FONTNAME",  (2,0), (2,-1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0,0), (-1,-1), C_DARK),
        ("ROWBACKGROUNDS", (0,0), (-1,-1), [C_LIGHT, C_WHITE]),
        ("GRID",      (0,0), (-1,-1), 0.3, C_BORDER),
        ("PADDING",   (0,0), (-1,-1), 5),
    ]))
    story += [mt, sp(4)]

    # ── 2. Summary ────────────────────────────────────────────────────────────
    story.append(Paragraph("AUDIT SUMMARY", H2))
    if total_excess > 0:
        summary_text = (
            f"This audit found that the hospital billed <b>{inr(total_billed)}</b> "
            f"while the approved insurance amount is <b>{inr(total_approved)}</b>. "
            f"The hospital charged <b>{inr(total_excess)} more than the approved limit</b>. "
            f"Compliance score: <b>{compliance_score:.0%}</b>."
        )
    else:
        summary_text = (
            f"This audit found that the hospital billed <b>{inr(total_billed)}</b>, "
            f"which is within the approved insurance amount of <b>{inr(total_approved)}</b>. "
            f"All charges are compliant. Compliance score: <b>{compliance_score:.0%}</b>."
        )
    story.append(Paragraph(summary_text, BODY))
    story.append(sp(2))

    # Amounts summary table
    amounts = [
        ["",                    "Amount"],
        ["Total Billed",        inr(total_billed)],
        ["Approved by Policy",  inr(total_approved)],
        ["Excess Charged",      inr(total_excess)],
        ["Compliance Score",    f"{compliance_score:.0%}"],
    ]
    at = Table(amounts, colWidths=[80*mm, 50*mm])
    at.setStyle(TableStyle([
        ("BACKGROUND",    (0,0), (-1,0),  C_DARK),
        ("TEXTCOLOR",     (0,0), (-1,0),  C_WHITE),
        ("FONTNAME",      (0,0), (-1,0),  "Helvetica-Bold"),
        ("FONTNAME",      (0,1), (-1,-1), "Helvetica"),
        ("FONTSIZE",      (0,0), (-1,-1), 10),
        ("ALIGN",         (1,0), (1,-1),  "RIGHT"),
        ("ROWBACKGROUNDS",(0,1), (-1,-1), [C_WHITE, C_LIGHT]),
        ("GRID",          (0,0), (-1,-1), 0.3, C_BORDER),
        ("PADDING",       (0,0), (-1,-1), 6),
        ("FONTNAME",      (0,-1),(0,-1),  "Helvetica-Bold"),
        ("TEXTCOLOR",     (1,-1),(1,-1),  C_GREEN if compliance_score >= 0.85 else C_AMBER if compliance_score >= 0.60 else C_RED),
    ]))
    story += [at, sp(4)]

    # ── 3. Billing Comparison Table ───────────────────────────────────────────
    if deviations:
        story.append(Paragraph("BILLING COMPARISON TABLE", H2))
        story.append(Paragraph(
            "The table below compares what the hospital charged against the approved insurance benchmark for each item.",
            BODY,
        ))
        story.append(sp(2))

        tbl_data = [["Item", "Billed (₹)", "Approved (₹)", "Difference (₹)", "Status"]]
        for d in deviations:
            item     = d.get("item", "").replace("_", " ").title()
            billed   = float(d.get("billed", 0))
            bench    = float(d.get("benchmark", 0))
            excess   = float(d.get("excess", 0))
            status   = d.get("status", "OK")
            status_display = {
                "OK":               "✓ OK",
                "SLIGHT_OVERCHARGE": "⚠ Slight",
                "OVERCHARGED":       "✗ Over",
            }.get(status, status)
            tbl_data.append([
                item,
                f"{billed:,.0f}",
                f"{bench:,.0f}",
                f"+{excess:,.0f}" if excess > 0 else "—",
                status_display,
            ])

        ct = Table(tbl_data, colWidths=[45*mm, 28*mm, 30*mm, 30*mm, 25*mm])
        # Build row-level styles
        row_styles = [
            ("BACKGROUND",  (0,0),  (-1,0),  C_DARK),
            ("TEXTCOLOR",   (0,0),  (-1,0),  C_WHITE),
            ("FONTNAME",    (0,0),  (-1,0),  "Helvetica-Bold"),
            ("FONTSIZE",    (0,0),  (-1,-1), 9),
            ("ALIGN",       (1,0),  (-1,-1), "RIGHT"),
            ("ALIGN",       (0,0),  (0,-1),  "LEFT"),
            ("GRID",        (0,0),  (-1,-1), 0.3, C_BORDER),
            ("PADDING",     (0,0),  (-1,-1), 5),
        ]
        for i, d in enumerate(deviations, start=1):
            status = d.get("status", "OK")
            if status == "OVERCHARGED":
                bg  = colors.HexColor("#fef2f2")
                row_styles.append(("BACKGROUND", (0,i), (-1,i), bg))
                row_styles.append(("TEXTCOLOR",  (4,i), (4,i),  C_RED))
                row_styles.append(("FONTNAME",   (4,i), (4,i),  "Helvetica-Bold"))
            elif status == "SLIGHT_OVERCHARGE":
                bg  = colors.HexColor("#fffbeb")
                row_styles.append(("BACKGROUND", (0,i), (-1,i), bg))
                row_styles.append(("TEXTCOLOR",  (4,i), (4,i),  C_AMBER))
                row_styles.append(("FONTNAME",   (4,i), (4,i),  "Helvetica-Bold"))
            else:
                row_styles.append(("TEXTCOLOR", (4,i), (4,i), C_GREEN))
                if i % 2 == 0:
                    row_styles.append(("BACKGROUND", (0,i), (-1,i), C_LIGHT))

        ct.setStyle(TableStyle(row_styles))
        story += [ct, sp(4)]

    # ── 4. Key Findings ───────────────────────────────────────────────────────
    flagged_items = [d for d in deviations if d.get("status") in ("OVERCHARGED", "SLIGHT_OVERCHARGE")]
    if flagged_items:
        story.append(Paragraph("KEY FINDINGS", H2))
        for d in flagged_items:
            item    = d.get("item","").replace("_"," ").title()
            excess  = float(d.get("excess", 0))
            pct     = float(d.get("pct_deviation", 0))
            expl    = d.get("explanation", f"{item} exceeds approved benchmark.")
            sev     = d.get("severity", "low")
            bullet  = "🔴" if sev in ("critical","high") else "🟡"
            story.append(Paragraph(f"{bullet}  <b>{item}</b> — overcharged by {inr(excess)} ({pct:.0f}% above limit)", BOLD))
            story.append(Paragraph(f"   {expl}", BODY))
        story.append(sp(2))

    # ── 5. Patient-Friendly Explanation ──────────────────────────────────────
    story.append(Paragraph("WHAT THIS MEANS FOR YOU", H2))
    story.append(Paragraph(
        "Insurance companies set approved rates for every medical procedure, room, and service. "
        "Hospitals must charge within these limits for insurance-covered claims. "
        "When a hospital charges more than the approved rate, the patient or insurer has the right "
        "to dispute and request a correction or refund.",
        BODY,
    ))
    if total_excess > 0:
        story.append(Paragraph(
            f"In your case, a total of <b>{inr(total_excess)}</b> was charged above the approved limits. "
            f"You may be entitled to a refund or adjustment of this amount.",
            BODY,
        ))
    story.append(sp(2))

    # ── 6. Final Verdict ──────────────────────────────────────────────────────
    story.append(Paragraph("FINAL VERDICT", H2))
    verdict_tbl = Table(
        [[Paragraph(f"<b>{verdict_label}</b>", ParagraphStyle("V", fontSize=16, fontName="Helvetica-Bold", textColor=C_WHITE))]],
        colWidths=[160*mm],
    )
    verdict_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), verdict_color),
        ("PADDING",    (0,0), (-1,-1), 10),
        ("ALIGN",      (0,0), (-1,-1), "CENTER"),
    ]))
    story += [verdict_tbl, sp(3)]
    story.append(Paragraph(action_text, BODY))
    story.append(sp(2))

    # ── 7. Action Guidance ────────────────────────────────────────────────────
    story.append(Paragraph("RECOMMENDED ACTIONS", H2))
    if verdict_label == "COMPLIANT":
        actions = [
            "No action is required.",
            "Your claim will proceed to settlement automatically.",
            "Keep this report for your records.",
        ]
    elif verdict_label == "REVIEW REQUIRED":
        actions = [
            "Contact the hospital billing department and request an itemized bill.",
            "Compare the itemized bill against this report.",
            "Use the 'File Dispute' feature in the app to generate a formal dispute letter.",
            f"Request a refund of {inr(total_excess)} for charges above approved limits.",
            "If unresolved within 15 days, escalate to your insurance company.",
        ]
    else:
        actions = [
            "File a formal dispute immediately using the app's dispute letter feature.",
            f"Request a full refund of {inr(total_excess)} in writing.",
            "Send a copy of this report to your insurance company.",
            "If not resolved in 15 days, file a complaint with IRDAI (Insurance Regulatory and Development Authority of India).",
            "Consider consumer forum if the amount warrants legal action.",
        ]
    for i, a in enumerate(actions, 1):
        story.append(Paragraph(f"{i}. {a}", BODY))
    story.append(sp(3))

    # ── 8. Legal Section ──────────────────────────────────────────────────────
    story.append(hr())
    legal = Table([[Paragraph(
        "<b>LEGAL NOTICE</b><br/>"
        "This report is generated by AutonomousClaim AI Audit System based on predefined insurance benchmarks "
        "registered with the insurer. It may be used as supporting evidence in any dispute or clarification "
        "with the hospital or insurance company. All comparisons are made against contractually agreed "
        "approved benchmarks (MIN of hospital package and policy limit). "
        "This document is computer-generated and does not require a signature to be valid.",
        ParagraphStyle("Legal", fontSize=8, textColor=colors.HexColor("#475569"), leading=12)
    )]], colWidths=[170*mm])
    legal.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), C_LIGHT),
        ("GRID",       (0,0), (-1,-1), 0.3, C_BORDER),
        ("PADDING",    (0,0), (-1,-1), 8),
    ]))
    story.append(legal)
    story.append(sp(2))
    story.append(Paragraph(
        f"Report ID: {claim_id} · Generated: {datetime.utcnow().strftime('%d %B %Y %H:%M UTC')} · "
        f"AutonomousClaim v4.0 · Audit Version v3.0",
        SMALL,
    ))

    doc.build(story)
    return buf.getvalue()
