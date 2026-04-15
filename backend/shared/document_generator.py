"""
Insurance Document Generator
Generates realistic PDFs for:
  - Aadhaar-like ID
  - Hospital Bill (with itemized line items)
  - Discharge Summary
  - Prescription

Each document follows strict schema and uses reportlab for PDF generation.
Noise simulation via Pillow (rotation, blur, JPEG compression artifacts).
Difficulty levels: easy / medium / hard
"""
from __future__ import annotations

import io
import math
import random
import string
from datetime import datetime, timedelta
from typing import Literal

DifficultyLevel = Literal["easy", "medium", "hard"]

# ── Synthetic data pools ───────────────────────────────────────────────────────

FIRST_NAMES = ["Rajesh", "Priya", "Amit", "Sunita", "Vikram", "Anjali", "Suresh",
               "Kavitha", "Ramesh", "Deepa", "Arjun", "Meena", "Kiran", "Pooja", "Nikhil"]
LAST_NAMES  = ["Kumar", "Sharma", "Patel", "Singh", "Reddy", "Nair", "Iyer",
               "Gupta", "Verma", "Rao", "Mehta", "Joshi", "Shah", "Mishra", "Das"]
HOSPITALS   = ["Apollo Hospitals", "Fortis Healthcare", "Manipal Hospitals",
               "Max Healthcare", "AIIMS Delhi", "Narayana Health", "Medanta Hospital",
               "Kokilaben Hospital", "Columbia Asia", "Aster CMI Hospital"]
CITIES      = ["Mumbai", "Delhi", "Bangalore", "Hyderabad", "Chennai", "Pune",
               "Kolkata", "Ahmedabad", "Jaipur", "Kochi"]
DIAGNOSES   = ["Acute Appendicitis", "Coronary Artery Disease", "Type 2 Diabetes Mellitus",
               "Fracture - Right Femur", "Urinary Tract Infection", "Hypertension",
               "Laparoscopic Cholecystectomy", "Knee Osteoarthritis", "Pneumonia",
               "Dengue Fever", "Acute Pancreatitis", "Cerebral Ischemia"]
MEDICINES   = ["Amoxicillin", "Metformin", "Amlodipine", "Pantoprazole", "Atorvastatin",
               "Cefixime", "Paracetamol", "Ibuprofen", "Omeprazole", "Azithromycin",
               "Ciprofloxacin", "Doxycycline", "Prednisolone", "Insulin Glargine"]
DOSAGES     = ["500mg twice daily", "250mg once daily", "10mg at bedtime",
               "1g three times daily", "40mg once daily", "5mg twice daily"]
PROCEDURES  = ["Laparoscopic Surgery", "Endoscopy", "ECG", "Echocardiography",
               "MRI Brain", "CT Abdomen", "X-Ray Chest", "Ultrasound Abdomen",
               "Blood Transfusion", "IV Antibiotics", "Physiotherapy"]


def _random_name() -> str:
    return f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"


def _random_aadhaar() -> str:
    return "".join(random.choices(string.digits, k=12))


def _random_date(days_back: int = 365) -> str:
    d = datetime.now() - timedelta(days=random.randint(1, days_back))
    return d.strftime("%d/%m/%Y")


def _random_bill_id() -> str:
    return "BILL-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))


def _random_address() -> str:
    return (f"{random.randint(1, 999)}, {random.choice(['MG Road','Park Street','Gandhi Nagar','Lake View'])},"
            f" {random.choice(CITIES)} - {random.randint(400001, 600099)}")


# ── PDF generation ─────────────────────────────────────────────────────────────

def _apply_noise(image_bytes: bytes, difficulty: DifficultyLevel) -> bytes:
    """Apply realistic document noise using Pillow."""
    try:
        from PIL import Image, ImageFilter
        import numpy as np

        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")

        if difficulty == "easy":
            # Minimal noise: slight JPEG compression
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=92)
            return buf.getvalue()

        elif difficulty == "medium":
            # Moderate: slight rotation + blur + JPEG
            angle = random.uniform(-1.5, 1.5)
            img   = img.rotate(angle, fillcolor=(255, 255, 255), expand=False)
            img   = img.filter(ImageFilter.GaussianBlur(radius=0.4))
            buf   = io.BytesIO()
            img.save(buf, format="JPEG", quality=82)
            return buf.getvalue()

        else:  # hard
            # Heavy: rotation + blur + noise + low quality
            angle = random.uniform(-3.0, 3.0)
            img   = img.rotate(angle, fillcolor=(255, 255, 255), expand=False)
            img   = img.filter(ImageFilter.GaussianBlur(radius=0.8))
            # Add pixel noise
            arr = np.array(img, dtype=np.int16)
            noise = np.random.randint(-12, 12, arr.shape, dtype=np.int16)
            arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
            img = Image.fromarray(arr)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=68)
            return buf.getvalue()

    except Exception:
        return image_bytes  # fallback: return as-is


def generate_aadhaar(difficulty: DifficultyLevel = "easy") -> tuple[bytes, dict]:
    """Generate Aadhaar-like ID document. Returns (pdf_bytes, schema_dict)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm

    name        = _random_name()
    dob         = _random_date(days_back=365*50)
    aadhaar_id  = _random_aadhaar()
    address     = _random_address()
    gender      = random.choice(["Male", "Female"])

    schema = {
        "document_type": "aadhaar",
        "name":          name,
        "dob":           dob,
        "aadhaar_id":    aadhaar_id,
        "address":       address,
        "gender":        gender,
    }

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=(85*mm, 54*mm),
                               leftMargin=4*mm, rightMargin=4*mm,
                               topMargin=4*mm, bottomMargin=4*mm)
    styles = getSampleStyleSheet()
    bold   = ParagraphStyle("bold", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8)
    normal = ParagraphStyle("normal", parent=styles["Normal"], fontSize=7)
    small  = ParagraphStyle("small", parent=styles["Normal"], fontSize=6)

    story = [
        Paragraph("GOVERNMENT OF INDIA", ParagraphStyle("hdr", parent=styles["Normal"], fontSize=6, textColor=colors.HexColor("#FF6600"), fontName="Helvetica-Bold")),
        Spacer(1, 2*mm),
        Paragraph(f"Name: <b>{name}</b>", normal),
        Paragraph(f"Date of Birth: {dob}", normal),
        Paragraph(f"Gender: {gender}", normal),
        Spacer(1, 2*mm),
        Paragraph(f"Address: {address}", small),
        Spacer(1, 2*mm),
        Paragraph(f"<b>{aadhaar_id[:4]} {aadhaar_id[4:8]} {aadhaar_id[8:]}</b>",
                  ParagraphStyle("uid", parent=styles["Normal"], fontSize=10, fontName="Helvetica-Bold")),
    ]
    doc.build(story)
    pdf_bytes = buf.getvalue()

    # Convert to JPEG image for OCR + noise
    img_bytes = _pdf_to_image_bytes(pdf_bytes)
    noisy     = _apply_noise(img_bytes, difficulty)
    return noisy, schema


def generate_hospital_bill(
    patient_name: str = "",
    difficulty: DifficultyLevel = "easy",
    amount_range: tuple = (20000, 300000),
) -> tuple[bytes, dict]:
    """Generate Hospital Bill PDF. Returns (img_bytes, schema_dict)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm

    hospital = random.choice(HOSPITALS)
    patient  = patient_name or _random_name()
    bill_id  = _random_bill_id()
    date     = _random_date(days_back=30)

    # Generate realistic line items
    base_items = [
        ("Room Charges (per day)", random.randint(3000, 8000)),
        ("Doctor Consultation", random.randint(2000, 5000)),
        ("Nursing Charges", random.randint(1500, 3000)),
        ("Medicines & Consumables", random.randint(5000, 30000)),
        ("Laboratory Tests", random.randint(3000, 15000)),
    ]
    # Add procedure-specific items
    extra = random.choice([
        ("Surgical Procedure", random.randint(15000, 80000)),
        ("Anaesthesia Charges", random.randint(8000, 25000)),
        ("ICU Charges", random.randint(10000, 40000)),
        ("Radiology (MRI/CT)", random.randint(5000, 20000)),
    ])
    line_items = base_items + [extra]
    # Adjust to be in range
    raw_total  = sum(c for _, c in line_items)
    target     = random.randint(*amount_range)
    scale      = target / raw_total
    line_items = [(desc, max(500, int(cost * scale))) for desc, cost in line_items]
    total      = sum(c for _, c in line_items)

    schema = {
        "document_type":  "hospital_bill",
        "hospital_name":  hospital,
        "patient_name":   patient,
        "bill_id":        bill_id,
        "date":           date,
        "line_items":     [{"description": d, "cost": c} for d, c in line_items],
        "total_amount":   total,
    }

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm,
                               topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    h1     = ParagraphStyle("h1", parent=styles["Normal"], fontSize=14, fontName="Helvetica-Bold", spaceAfter=4)
    h2     = ParagraphStyle("h2", parent=styles["Normal"], fontSize=11, fontName="Helvetica-Bold", spaceAfter=2)
    normal = styles["Normal"]

    table_data = [["Description", "Amount (₹)"]]
    for desc, cost in line_items:
        table_data.append([desc, f"{cost:,}"])
    table_data.append(["", ""])
    table_data.append(["TOTAL AMOUNT", f"₹ {total:,}"])

    t = Table(table_data, colWidths=[130*mm, 40*mm])
    t.setStyle(TableStyle([
        ("BACKGROUND",  (0, 0), (-1, 0),    colors.HexColor("#2c3e50")),
        ("TEXTCOLOR",   (0, 0), (-1, 0),    colors.white),
        ("FONTNAME",    (0, 0), (-1, 0),    "Helvetica-Bold"),
        ("FONTSIZE",    (0, 0), (-1, 0),    10),
        ("ALIGN",       (1, 0), (1, -1),    "RIGHT"),
        ("GRID",        (0, 0), (-1, -2),   0.5, colors.grey),
        ("FONTNAME",    (0, -1), (-1, -1),  "Helvetica-Bold"),
        ("FONTSIZE",    (0, -1), (-1, -1),  11),
        ("BACKGROUND",  (0, -1), (-1, -1),  colors.HexColor("#ecf0f1")),
        ("LINEABOVE",   (0, -1), (-1, -1),  1.5, colors.black),
    ]))

    story = [
        Paragraph(hospital, h1),
        Paragraph("HOSPITAL BILL / TAX INVOICE", h2),
        Spacer(1, 5*mm),
        Paragraph(f"Bill ID: {bill_id}"),
        Paragraph(f"Date: {date}"),
        Paragraph(f"Patient Name: {patient}"),
        Spacer(1, 5*mm),
        t,
        Spacer(1, 10*mm),
        Paragraph("Authorized Signatory: _____________________", normal),
        Paragraph("This is a computer-generated document.", normal),
    ]
    doc.build(story)
    pdf_bytes = buf.getvalue()
    img_bytes = _pdf_to_image_bytes(pdf_bytes)
    return _apply_noise(img_bytes, difficulty), schema


def generate_discharge_summary(
    patient_name: str = "",
    diagnosis: str = "",
    difficulty: DifficultyLevel = "easy",
) -> tuple[bytes, dict]:
    """Generate Discharge Summary PDF."""
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm

    patient       = patient_name or _random_name()
    hospital      = random.choice(HOSPITALS)
    diag          = diagnosis or random.choice(DIAGNOSES)
    admission_dt  = datetime.now() - timedelta(days=random.randint(3, 14))
    discharge_dt  = datetime.now() - timedelta(days=random.randint(0, 2))
    procs         = random.sample(PROCEDURES, k=random.randint(2, 4))
    doctor_notes  = (
        f"Patient {patient} was admitted with {diag}. "
        f"Treatment was provided including {', '.join(procs[:2])}. "
        f"Patient showed improvement and was discharged in stable condition. "
        f"Follow-up advised after 2 weeks."
    )

    schema = {
        "document_type":   "discharge_summary",
        "patient_name":    patient,
        "hospital_name":   hospital,
        "admission_date":  admission_dt.strftime("%d/%m/%Y"),
        "discharge_date":  discharge_dt.strftime("%d/%m/%Y"),
        "diagnosis":       diag,
        "procedures":      procs,
        "doctor_notes":    doctor_notes,
    }

    buf    = io.BytesIO()
    doc    = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm,
                               topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()
    h1     = ParagraphStyle("h1", parent=styles["Normal"], fontSize=13, fontName="Helvetica-Bold", spaceAfter=3)
    label  = ParagraphStyle("label", parent=styles["Normal"], fontSize=10, fontName="Helvetica-Bold")
    body   = styles["Normal"]

    def field(lbl, val):
        return [Paragraph(f"{lbl}:", label), Paragraph(str(val), body), Spacer(1, 3*mm)]

    story = [
        Paragraph(hospital, h1),
        Paragraph("DISCHARGE SUMMARY", ParagraphStyle("sub", parent=styles["Normal"], fontSize=11, spaceAfter=6)),
        Spacer(1, 5*mm),
    ]
    for lbl, val in [
        ("Patient Name", patient),
        ("Admission Date", schema["admission_date"]),
        ("Discharge Date", schema["discharge_date"]),
        ("Diagnosis", diag),
        ("Procedures Performed", ", ".join(procs)),
        ("Doctor's Notes", doctor_notes),
    ]:
        story.extend(field(lbl, val))

    story.append(Spacer(1, 10*mm))
    story.append(Paragraph("Doctor Signature: _____________________", body))
    doc.build(story)
    pdf_bytes = buf.getvalue()
    img_bytes = _pdf_to_image_bytes(pdf_bytes)
    return _apply_noise(img_bytes, difficulty), schema


def generate_prescription(
    patient_name: str = "",
    difficulty: DifficultyLevel = "easy",
) -> tuple[bytes, dict]:
    """Generate Prescription PDF."""
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    patient  = patient_name or _random_name()
    hospital = random.choice(HOSPITALS)
    meds     = [
        {"name": m, "dosage": random.choice(DOSAGES), "duration": f"{random.randint(3,14)} days"}
        for m in random.sample(MEDICINES, k=random.randint(2, 5))
    ]

    schema = {
        "document_type": "prescription",
        "patient_name":  patient,
        "hospital_name": hospital,
        "date":          _random_date(days_back=7),
        "medicines":     meds,
    }

    buf   = io.BytesIO()
    doc   = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm,
                              topMargin=15*mm, bottomMargin=15*mm)
    styles = getSampleStyleSheet()

    tdata = [["Medicine", "Dosage", "Duration"]] + \
            [[m["name"], m["dosage"], m["duration"]] for m in meds]
    t = Table(tdata, colWidths=[70*mm, 70*mm, 30*mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2980b9")),
        ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
        ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID",       (0, 0), (-1, -1), 0.5, colors.grey),
    ]))

    story = [
        Paragraph(hospital, ParagraphStyle("h1", parent=styles["Normal"], fontSize=13, fontName="Helvetica-Bold")),
        Paragraph("PRESCRIPTION", styles["Normal"]),
        Spacer(1, 5*mm),
        Paragraph(f"Patient Name: {patient}"),
        Paragraph(f"Date: {schema['date']}"),
        Spacer(1, 5*mm),
        Paragraph("Rx:", ParagraphStyle("rx", parent=styles["Normal"], fontSize=12, fontName="Helvetica-Bold")),
        Spacer(1, 3*mm),
        t,
        Spacer(1, 10*mm),
        Paragraph("Doctor Signature: _____________________", styles["Normal"]),
    ]
    doc.build(story)
    pdf_bytes = buf.getvalue()
    img_bytes = _pdf_to_image_bytes(pdf_bytes)
    return _apply_noise(img_bytes, difficulty), schema


def _pdf_to_image_bytes(pdf_bytes: bytes, dpi: int = 150) -> bytes:
    """Convert first page of PDF to JPEG image bytes for OCR."""
    try:
        import fitz  # PyMuPDF
        doc  = fitz.open(stream=pdf_bytes, filetype="pdf")
        page = doc[0]
        mat  = fitz.Matrix(dpi / 72, dpi / 72)
        pix  = page.get_pixmap(matrix=mat)
        return pix.tobytes("jpeg")
    except ImportError:
        pass

    try:
        # Fallback: pdf2image (requires poppler)
        from pdf2image import convert_from_bytes
        imgs = convert_from_bytes(pdf_bytes, dpi=dpi)
        buf  = io.BytesIO()
        imgs[0].save(buf, format="JPEG")
        return buf.getvalue()
    except Exception:
        pass

    # Last fallback: return PDF as-is (Tesseract can handle PDFs)
    return pdf_bytes


def generate_claim_documents(
    patient_name: str,
    diagnosis: str,
    amount: float,
    difficulty: DifficultyLevel = "easy",
) -> dict[str, tuple[bytes, dict]]:
    """
    Generate a complete set of claim documents for a patient.
    Returns dict of {doc_type: (image_bytes, schema_dict)}.
    """
    return {
        "aadhaar":          generate_aadhaar(difficulty),
        "hospital_bill":    generate_hospital_bill(patient_name, difficulty, (int(amount*0.9), int(amount*1.1))),
        "discharge_summary": generate_discharge_summary(patient_name, diagnosis, difficulty),
        "prescription":     generate_prescription(patient_name, difficulty),
    }
