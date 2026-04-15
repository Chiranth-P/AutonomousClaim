"""
OCR Service — Phase 1.5 (upgraded)
- File-type-specific preprocessing (image vs PDF)
- Document type classification via keyword detection
- Detailed confidence breakdown (overall, text_density, image_quality)
- Auto-rotation for skewed images
- Graceful error handling for corrupt files
"""
from __future__ import annotations
import io, re
from typing import Optional
from PIL import Image, ImageFilter, ImageEnhance, ImageOps
import numpy as np


# ── Document type classification ───────────────────────────────────────────────

DOC_TYPE_KEYWORDS = {
    "hospital_bill": [
        "bill", "invoice", "total amount", "charges", "room rent",
        "doctor fee", "medicine", "pharmacy", "payment", "tax invoice",
        "bill id", "bill no", "receipt",
    ],
    "discharge_summary": [
        "discharge summary", "discharge date", "admission date",
        "diagnosis", "treatment", "doctor notes", "follow up",
        "clinical summary", "condition at discharge", "procedures performed",
    ],
    "prescription": [
        "prescription", "rx", "dosage", "tablets", "capsules",
        "medicines prescribed", "duration", "refill", "sig",
    ],
    "aadhaar": [
        "aadhaar", "uid", "unique identification", "government of india",
        "dob", "date of birth", "enrolment",
    ],
    "lab_report": [
        "laboratory", "lab report", "test results", "reference range",
        "haemoglobin", "platelet", "glucose", "creatinine", "report",
    ],
}

def classify_document(text: str) -> str:
    """Classify document type from OCR text using keyword scoring."""
    text_lower = text.lower()
    scores = {}
    for doc_type, keywords in DOC_TYPE_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in text_lower)
        scores[doc_type] = score
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "unknown"


# ── Image preprocessing ────────────────────────────────────────────────────────

def _auto_rotate(img: Image.Image) -> Image.Image:
    """Auto-rotate image using EXIF data or OSD."""
    try:
        import pytesseract
        osd  = pytesseract.image_to_osd(img, output_type=pytesseract.Output.DICT)
        angle = osd.get("rotate", 0)
        if angle and angle != 0:
            img = img.rotate(-angle, expand=True, fillcolor=255)
    except Exception:
        pass
    return img


def _preprocess_image(img: Image.Image) -> tuple[Image.Image, float]:
    """
    Preprocess image for OCR. Returns (processed_image, image_quality_score).
    Steps: grayscale → upscale → denoise → contrast → binarize
    """
    # Assess quality before processing
    arr_raw      = np.array(img.convert("L"))
    image_quality = round(float(np.std(arr_raw) / 128), 3)  # contrast metric
    image_quality = min(1.0, image_quality)

    # 1. Grayscale
    img = img.convert("L")

    # 2. Auto-rotate
    img = _auto_rotate(img)

    # 3. Upscale if small (Tesseract works best at 300+ DPI equivalent)
    w, h = img.size
    if w < 1400:
        scale = 1800 / w
        img   = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    # 4. Denoise
    img = img.filter(ImageFilter.MedianFilter(size=3))

    # 5. Enhance contrast
    img = ImageEnhance.Contrast(img).enhance(2.0)

    # 6. Binarize (adaptive threshold approximation)
    arr       = np.array(img, dtype=np.float32)
    threshold = arr.mean() - arr.std() * 0.15
    arr       = (arr > threshold).astype(np.uint8) * 255
    img       = Image.fromarray(arr)

    return img, image_quality


def _preprocess_pdf_page(img: Image.Image) -> tuple[Image.Image, float]:
    """
    PDF pages get higher DPI treatment and gentler processing
    (they're usually cleaner than scanned images).
    """
    arr_raw      = np.array(img.convert("L"))
    image_quality = min(1.0, float(np.std(arr_raw) / 128))

    img = img.convert("L")
    w, h = img.size
    if w < 1600:
        scale = 2000 / w
        img   = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)

    # Lighter denoising for PDFs
    img = img.filter(ImageFilter.GaussianBlur(radius=0.3))
    img = ImageEnhance.Contrast(img).enhance(1.5)
    img = ImageEnhance.Sharpness(img).enhance(1.5)

    return img, image_quality


# ── PDF handling ───────────────────────────────────────────────────────────────

def _pdf_extract_text_direct(file_bytes: bytes) -> str:
    """
    Extract text directly from vector PDFs using pdfplumber.
    No image conversion needed — works on text-based PDFs.
    Falls back to empty string if unavailable.
    """
    try:
        import pdfplumber, io
        text_parts = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
        return "\n".join(text_parts)
    except Exception as e:
        return ""


def _pdf_to_images(file_bytes: bytes, dpi: int = 200) -> list[Image.Image]:
    """Convert PDF to list of PIL images — one per page."""
    try:
        import fitz
        doc    = fitz.open(stream=file_bytes, filetype="pdf")
        images = []
        mat    = fitz.Matrix(dpi / 72, dpi / 72)
        for page in doc:
            pix = page.get_pixmap(matrix=mat)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            images.append(img)
        doc.close()
        return images
    except Exception as e:
        raise ValueError(f"PDF conversion failed: {e}")


# ── Tesseract OCR ──────────────────────────────────────────────────────────────

def _run_tesseract(img: Image.Image) -> tuple[str, float, float]:
    """
    Run Tesseract. Returns (text, word_confidence, text_density).
    """
    import pytesseract
    config = "--oem 3 --psm 6 -c preserve_interword_spaces=1"
    data   = pytesseract.image_to_data(img, config=config,
                                        output_type=pytesseract.Output.DICT)
    text   = pytesseract.image_to_string(img, config=config)

    # Word confidence
    confs = [c for c in data["conf"] if c != -1 and c >= 0]
    avg_conf = (sum(confs) / len(confs) / 100) if confs else 0.0

    # Text density: ratio of text pixels to total
    words       = [w for w in data["text"] if w.strip()]
    text_density = min(1.0, len(words) / 100)

    return text, round(avg_conf, 3), round(text_density, 3)


# ── Main entry point ───────────────────────────────────────────────────────────

def _clean_text(raw: str) -> str:
    """Normalize OCR text for downstream LLM processing."""
    text = raw.lower()
    text = re.sub(r'\s+', ' ', text)           # collapse whitespace
    text = re.sub(r'[^\w\s₹.,:/\-\(\)]', ' ', text)  # remove noise chars
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def extract_text_from_bytes(
    file_bytes: bytes,
    mime_type:  str = "image/jpeg",
    doc_label:  str = "unknown",
    max_retries: int = 3,
) -> dict:
    """
    Full OCR pipeline with retry support.
    Returns structured result with raw_text, cleaned_text,
    confidence breakdown, document type, and processing_time_ms.
    """
    import time
    is_pdf = mime_type == "application/pdf" or file_bytes[:4] == b"%PDF"
    t_start = time.monotonic()

    # ── Fast path: direct text extraction for vector PDFs (no Tesseract needed) ──
    if is_pdf:
        direct_text = _pdf_extract_text_direct(file_bytes)
        if direct_text and len(direct_text.strip()) > 50:
            print(f"[ocr] using pdfplumber direct extraction ({len(direct_text)} chars)")
            return {
                "success":       True,
                "raw_text":      direct_text,
                "cleaned_text":  direct_text.lower(),
                "page_count":    1,
                "document_type": classify_document(direct_text),
                "confidence": {
                    "overall":       0.92,
                    "word_accuracy": 0.95,
                    "text_density":  min(1.0, len(direct_text.split()) / 100),
                    "image_quality": 1.0,
                },
                "method": "pdfplumber_direct",
                "attempt": 1,
            }

    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            if len(file_bytes) < 100:
                raise ValueError("File appears to be empty or corrupt")

            if is_pdf:
                images     = _pdf_to_images(file_bytes)
                preprocess = _preprocess_pdf_page
            else:
                try:
                    raw_img = Image.open(io.BytesIO(file_bytes))
                    images  = [raw_img]
                except Exception:
                    raise ValueError("Cannot open image — file may be corrupt or unsupported format")
                preprocess = _preprocess_image

            all_texts        = []
            word_confidences = []
            text_densities   = []
            image_qualities  = []

            for img in images:
                processed, iq = preprocess(img)
                text, wc, td  = _run_tesseract(processed)
                all_texts.append(text)
                word_confidences.append(wc)
                text_densities.append(td)
                image_qualities.append(iq)

            raw_text     = "\n\n--- PAGE BREAK ---\n\n".join(all_texts)
            cleaned_text = _clean_text(raw_text)

            overall_conf = round(
                0.6 * (sum(word_confidences) / len(word_confidences)) +
                0.2 * (sum(text_densities)   / len(text_densities))   +
                0.2 * (sum(image_qualities)  / len(image_qualities)),
                3,
            )

            doc_type = classify_document(raw_text)
            label_map = {
                "bill":      "hospital_bill",
                "discharge": "discharge_summary",
                "rx":        "prescription",
                "aadhaar":   "aadhaar",
                "lab":       "lab_report",
            }
            for key, mapped in label_map.items():
                if key in doc_label.lower():
                    doc_type = mapped
                    break

            processing_time_ms = round((time.monotonic() - t_start) * 1000, 1)

            return {
                "raw_text":           raw_text,
                "cleaned_text":       cleaned_text,
                "page_count":         len(images),
                "document_type":      doc_type,
                "ocr_status":         "complete",
                "attempt":            attempt,
                "processing_time_ms": processing_time_ms,
                "confidence": {
                    "overall":       overall_conf,
                    "word_accuracy": round(sum(word_confidences) / len(word_confidences), 3),
                    "text_density":  round(sum(text_densities)   / len(text_densities), 3),
                    "image_quality": round(sum(image_qualities)  / len(image_qualities), 3),
                },
                "is_pdf":  is_pdf,
                "method":  "tesseract_oem3_psm6",
                "success": True,
            }

        except Exception as e:
            last_error = str(e)
            print(f"[ocr] attempt {attempt}/{max_retries} failed: {e}")
            if attempt == max_retries:
                break

    processing_time_ms = round((time.monotonic() - t_start) * 1000, 1)
    return {
        "raw_text":           "",
        "cleaned_text":       "",
        "page_count":         0,
        "document_type":      "unknown",
        "ocr_status":         "failed",
        "attempt":            max_retries,
        "processing_time_ms": processing_time_ms,
        "confidence": {
            "overall": 0.0, "word_accuracy": 0.0,
            "text_density": 0.0, "image_quality": 0.0,
        },
        "is_pdf":  is_pdf,
        "method":  "failed",
        "success": False,
        "error":   last_error,
    }
