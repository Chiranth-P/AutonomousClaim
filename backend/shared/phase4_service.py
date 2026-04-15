"""
Phase 4 — Report + Dispute + Admin APIs
Shared service module imported by patient BFF and admin BFF.

Features:
  1. Patient report generator (Groq LLM → simple English)
  2. PDF report generation (reportlab)
  3. Dispute letter generator (Groq LLM → formal letter)
  4. Dispute workflow (DB + Kafka)
  5. Admin review endpoints
"""
from __future__ import annotations

import io
import json
import os
from datetime import datetime
from typing import Optional

import httpx

LLM_GATEWAY_URL = os.getenv("LLM_GATEWAY_URL", "http://llm-gateway:8210")


# ── 1. Patient Report Generator ───────────────────────────────────────────────

async def generate_patient_report(
    claim_id:         str,
    audit_report:     dict,
    extracted_fields: dict,
) -> str:
    """
    Use Groq LLM to generate a patient-friendly audit report.
    Falls back to template if LLM unavailable.
    """
    total_billed  = audit_report.get("total_billed", 0)
    total_approved = audit_report.get("total_approved", 0)
    total_excess  = audit_report.get("total_excess", 0)
    compliance    = audit_report.get("compliance_score", 1.0)
    decision      = audit_report.get("audit_decision", "COMPLIANT")
    deviations    = audit_report.get("deviations", [])
    flagged       = [d for d in deviations if d.get("flagged")]

    flagged_text = "\n".join(
        f"- {d['item'].replace('_',' ').title()}: "
        f"billed ₹{d['billed']:,.0f}, approved ₹{d['benchmark']:,.0f}, "
        f"excess ₹{d['excess']:,.0f} ({d['pct_deviation']:.0f}% over limit). "
        f"{d.get('explanation','')}"
        for d in flagged[:5]
    ) or "No significant deviations found."

    prompt = f"""You are a patient advocate explaining a hospital bill audit in simple English.
Use short sentences. No medical or insurance jargon. Be empathetic but factual.
IMPORTANT: Output ONLY plain text. Do NOT use JSON, markdown, or code blocks.

AUDIT DETAILS:
- Total billed by hospital: ₹{total_billed:,.0f}
- Total approved by insurance: ₹{total_approved:,.0f}
- Excess charged: ₹{total_excess:,.0f}
- Compliance score: {compliance:.0%}
- Audit decision: {decision}

Flagged items:
{flagged_text}

Write a clear patient report with EXACTLY these 4 sections in plain text:

1. SUMMARY
(2-3 sentences explaining what happened with the bill)

2. WHAT LOOKS UNUSUAL
(bullet points starting with • for each flagged item in plain language)

3. ESTIMATED EXTRA CHARGES
(simple breakdown of what was overcharged and by how much, using ₹ symbol)

4. WHAT YOU SHOULD DO NEXT
(3-4 numbered actionable steps the patient can take)

Rules:
- Plain text only, no JSON, no markdown
- Use ₹ for all amounts
- Keep tone calm and helpful"""

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                f"{LLM_GATEWAY_URL}/llm/generate",
                json={"prompt": prompt, "claim_id": claim_id,
                      "use_case": "patient_report", "max_tokens": 600},
            )
            resp.raise_for_status()
            data = resp.json()
            if not data.get("fallback"):
                return data["text"]
    except Exception as e:
        print(f"[phase4] LLM report failed: {e}")

    # Template fallback
    return f"""1. SUMMARY
Your hospital bill of ₹{total_billed:,.0f} has been reviewed against approved insurance rates.
Our AI audit found that ₹{total_excess:,.0f} was charged above the approved limits.
Compliance score: {compliance:.0%}.

2. WHAT LOOKS UNUSUAL
{chr(10).join(f'• {d["item"].replace("_"," ").title()}: ₹{d["excess"]:,.0f} above approved rate ({d["pct_deviation"]:.0f}% over limit)' for d in flagged) or '• No significant issues found.'}

3. ESTIMATED EXTRA CHARGES
Total excess: ₹{total_excess:,.0f}
Approved amount: ₹{total_approved:,.0f}
You may be entitled to a refund of up to ₹{total_excess:,.0f}.

4. WHAT YOU SHOULD DO NEXT
• Review the flagged items with your hospital billing department.
• Request itemized bill clarification in writing.
• File a formal dispute using the dispute letter provided.
• Contact your insurance company with this audit report as evidence."""


# ── 2. PDF Report Generator ───────────────────────────────────────────────────

def generate_pdf_report(
    claim_id:     str,
    report_text:  str,
    audit_report: dict,
) -> bytes:
    """
    Generate a downloadable PDF audit report using reportlab.
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable,
    )

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=A4,
                               leftMargin=20*mm, rightMargin=20*mm,
                               topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()

    H1 = ParagraphStyle("H1", parent=styles["Normal"], fontSize=18,
                         fontName="Helvetica-Bold", spaceAfter=4, textColor=colors.HexColor("#1e293b"))
    H2 = ParagraphStyle("H2", parent=styles["Normal"], fontSize=12,
                         fontName="Helvetica-Bold", spaceAfter=4, textColor=colors.HexColor("#3b82f6"))
    BODY = ParagraphStyle("BODY", parent=styles["Normal"], fontSize=10,
                           spaceAfter=4, textColor=colors.HexColor("#374151"), leading=14)
    SMALL = ParagraphStyle("SMALL", parent=styles["Normal"], fontSize=8,
                            textColor=colors.HexColor("#6b7280"))

    compliance    = audit_report.get("compliance_score", 1.0)
    total_billed  = audit_report.get("total_billed", 0)
    total_approved = audit_report.get("total_approved", 0)
    total_excess  = audit_report.get("total_excess", 0)
    decision      = audit_report.get("audit_decision", "COMPLIANT")
    deviations    = audit_report.get("deviations", [])

    dec_color = (colors.HexColor("#10b981") if decision == "COMPLIANT"
                 else colors.HexColor("#f59e0b") if decision == "REVIEW_REQUIRED"
                 else colors.HexColor("#ef4444"))

    story = [
        Paragraph("AutonomousClaim Insurance", SMALL),
        Paragraph("CLAIM AUDIT REPORT", H1),
        Paragraph(f"Claim ID: {claim_id}", SMALL),
        Paragraph(f"Generated: {datetime.utcnow().strftime('%d %B %Y, %H:%M UTC')}", SMALL),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#e2e8f0"), spaceAfter=10),

        # Summary cards
        Paragraph("AUDIT SUMMARY", H2),
    ]

    # Summary table
    summary_data = [
        ["Metric", "Value"],
        ["Total Billed",       f"₹{total_billed:,.0f}"],
        ["Approved by Policy", f"₹{total_approved:,.0f}"],
        ["Excess Charged",     f"₹{total_excess:,.0f}"],
        ["Compliance Score",   f"{compliance:.0%}"],
        ["Audit Decision",     decision.replace("_", " ")],
    ]
    t = Table(summary_data, colWidths=[80*mm, 80*mm])
    t.setStyle(TableStyle([
        ("BACKGROUND",  (0, 0), (-1, 0),  colors.HexColor("#1e293b")),
        ("TEXTCOLOR",   (0, 0), (-1, 0),  colors.white),
        ("FONTNAME",    (0, 0), (-1, 0),  "Helvetica-Bold"),
        ("FONTSIZE",    (0, 0), (-1, -1), 10),
        ("GRID",        (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("BACKGROUND",  (0, -1), (-1, -1), colors.HexColor("#fef3c7")),
        ("TEXTCOLOR",   (0, -1), (-1, -1), dec_color),
        ("FONTNAME",    (0, -1), (-1, -1), "Helvetica-Bold"),
        ("ALIGN",       (1, 0), (1, -1),   "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f8fafc")]),
    ]))
    story += [t, Spacer(1, 8*mm)]

    # Deviations table
    if deviations:
        story.append(Paragraph("ITEM-BY-ITEM BREAKDOWN", H2))
        dev_data = [["Item", "Billed", "Approved", "Excess", "Deviation", "Severity"]]
        for d in deviations:
            dev_data.append([
                d["item"].replace("_", " ").title(),
                f"₹{d['billed']:,.0f}",
                f"₹{d['benchmark']:,.0f}",
                f"₹{d['excess']:,.0f}",
                f"{d['pct_deviation']:.0f}%",
                d.get("severity", "none").upper(),
            ])
        dt = Table(dev_data, colWidths=[45*mm, 25*mm, 25*mm, 25*mm, 22*mm, 18*mm])
        dt.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0),  colors.HexColor("#1e293b")),
            ("TEXTCOLOR",  (0, 0), (-1, 0),  colors.white),
            ("FONTNAME",   (0, 0), (-1, 0),  "Helvetica-Bold"),
            ("FONTSIZE",   (0, 0), (-1, -1), 8),
            ("GRID",       (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
            ("ALIGN",      (1, 0), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0,1),(-1,-1), [colors.white, colors.HexColor("#f8fafc")]),
        ]))
        story += [dt, Spacer(1, 8*mm)]

    # Report text
    story.append(Paragraph("PATIENT REPORT", H2))
    for line in report_text.split("\n"):
        line = line.strip()
        if not line:
            story.append(Spacer(1, 3*mm))
        elif line[0].isdigit() and ". " in line[:4]:
            story.append(Paragraph(f"<b>{line}</b>", BODY))
        elif line.startswith("•") or line.startswith("-"):
            story.append(Paragraph(f"&nbsp;&nbsp;&nbsp;{line}", BODY))
        else:
            story.append(Paragraph(line, BODY))

    story += [
        Spacer(1, 10*mm),
        HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#e2e8f0")),
        Paragraph("This report is generated by AutonomousClaim AI Audit System. "
                  "For disputes, use the official dispute letter provided separately.", SMALL),
    ]

    doc.build(story)
    return buf.getvalue()


# ── 3. Dispute Letter Generator ───────────────────────────────────────────────

async def generate_dispute_letter(
    claim_id:     str,
    audit_report: dict,
    patient_name: str = "The Insured Patient",
    hospital_name: str = "The Hospital",
) -> str:
    """
    Use Groq LLM to generate a formal dispute letter.
    """
    deviations = audit_report.get("deviations", [])
    flagged    = [d for d in deviations if d.get("flagged")]
    total_excess = audit_report.get("total_excess", 0)

    flagged_text = "\n".join(
        f"  - {d['item'].replace('_',' ').title()}: "
        f"Billed ₹{d['billed']:,.0f}, Approved ₹{d['benchmark']:,.0f}, "
        f"Excess ₹{d['excess']:,.0f}"
        for d in flagged
    ) or "  - No specific items flagged."

    prompt = f"""Write a formal dispute letter from a patient to a hospital regarding overcharging.
Use professional legal language. Be firm but respectful.

DETAILS:
- Claim ID: {claim_id}
- Patient: {patient_name}  
- Hospital: {hospital_name}
- Total excess charged: ₹{total_excess:,.0f}
- Date: {datetime.utcnow().strftime('%d %B %Y')}

Overcharged items:
{flagged_text}

The letter must include:
1. Formal salutation
2. Reference to claim ID
3. Statement of overcharging with specific amounts
4. Reference to insurance policy terms and approved benchmarks
5. Request for refund of excess amount
6. Deadline for response (15 days)
7. Mention of escalation to IRDAI if unresolved
8. Professional closing

Format as a complete ready-to-send letter."""

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                f"{LLM_GATEWAY_URL}/llm/generate",
                json={"prompt": prompt, "claim_id": claim_id,
                      "use_case": "dispute_letter", "max_tokens": 700},
            )
            resp.raise_for_status()
            data = resp.json()
            if not data.get("fallback"):
                return data["text"]
    except Exception as e:
        print(f"[phase4] LLM dispute letter failed: {e}")

    # Template fallback
    return f"""Date: {datetime.utcnow().strftime('%d %B %Y')}

To,
The Billing Department,
{hospital_name}

Subject: Formal Dispute — Overcharging on Claim ID: {claim_id}

Dear Sir/Madam,

I, {patient_name}, am writing to formally dispute the billing on the above-referenced claim. An independent AI-assisted audit of my hospital bill has identified excess charges totalling ₹{total_excess:,.0f} above the insurance-approved benchmark rates.

The following items were found to exceed approved rates:
{flagged_text}

I request that your billing department review these charges against the contractually agreed rates between your hospital and my insurance provider, and issue a refund or correction of ₹{total_excess:,.0f} within 15 days of receipt of this letter.

If this matter is not resolved within the stipulated time, I reserve the right to escalate this dispute to the Insurance Regulatory and Development Authority of India (IRDAI) and the relevant consumer forum.

Please acknowledge receipt of this letter within 3 working days.

Yours faithfully,
{patient_name}
Claim Reference: {claim_id}
Date: {datetime.utcnow().strftime('%d %B %Y')}"""
