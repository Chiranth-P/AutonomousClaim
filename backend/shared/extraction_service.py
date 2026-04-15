"""
Phase 2 — LLM Structured Extraction
Converts raw OCR text → validated structured JSON.

Pipeline:
1. Build document-type-specific prompt
2. Call Groq LLM (llama-3.1-8b-instant) via LLM Gateway
3. Parse + validate JSON response
4. Regex fallback for any missing fields
5. Compute per-field confidence scores
6. Return fully structured extraction result

Schema per document type:
  hospital_bill      → patient_name, hospital_name, bill_id, date, line_items, total_amount, room_charges, doctor_fee, medicine_charges, other_charges
  discharge_summary  → patient_name, hospital_name, admission_date, discharge_date, diagnosis, procedures, doctor_notes
  prescription       → patient_name, hospital_name, medicines (name, dosage, duration)
  aadhaar            → name, dob, aadhaar_id, address, gender
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Optional

import httpx

EXTRACTION_VERSION = "v2.1"

LLM_GATEWAY_URL = os.getenv("LLM_GATEWAY_URL", "http://llm-gateway:8210")

# ── Schemas ────────────────────────────────────────────────────────────────────

SCHEMAS = {
    "hospital_bill": {
        "patient_name":      {"type": "str",   "required": True},
        "hospital_name":     {"type": "str",   "required": True},
        "bill_id":           {"type": "str",   "required": False},
        "date":              {"type": "str",   "required": False},
        "total_amount":      {"type": "float", "required": True},
        "room_charges":      {"type": "float", "required": False},
        "doctor_fee":        {"type": "float", "required": False},
        "medicine_charges":  {"type": "float", "required": False},
        "other_charges":     {"type": "float", "required": False},
        "line_items":        {"type": "list",  "required": False},
    },
    "discharge_summary": {
        "patient_name":    {"type": "str",  "required": True},
        "hospital_name":   {"type": "str",  "required": True},
        "admission_date":  {"type": "str",  "required": False},
        "discharge_date":  {"type": "str",  "required": False},
        "diagnosis":       {"type": "str",  "required": True},
        "procedures":      {"type": "list", "required": False},
        "doctor_notes":    {"type": "str",  "required": False},
    },
    "prescription": {
        "patient_name":  {"type": "str",  "required": True},
        "hospital_name": {"type": "str",  "required": False},
        "date":          {"type": "str",  "required": False},
        "medicines":     {"type": "list", "required": True},
    },
    "aadhaar": {
        "name":        {"type": "str", "required": True},
        "dob":         {"type": "str", "required": False},
        "aadhaar_id":  {"type": "str", "required": True},
        "address":     {"type": "str", "required": False},
        "gender":      {"type": "str", "required": False},
    },
}



# ── Currency Normalizer ────────────────────────────────────────────────────────

def _normalize_amount(value) -> Optional[float]:
    """Normalize any currency representation to float."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).lower().strip()
    # Remove currency symbols and labels
    s = re.sub(r'[₹rsinr$,\s]', '', s)
    # Handle k/lakh shorthand
    if s.endswith('k'):
        try: return float(s[:-1]) * 1000
        except: pass
    if 'lakh' in s or 'lac' in s:
        s = re.sub(r'lakh|lac', '', s).strip()
        try: return float(s) * 100000
        except: pass
    try:
        return float(s)
    except Exception:
        return None

# ── LLM Prompt Builder ────────────────────────────────────────────────────────

def _build_prompt(doc_type: str, cleaned_text: str) -> str:
    prompts = {
        "hospital_bill": f"""You are an expert at extracting structured data from Indian hospital bills.

Extract the following fields from this OCR text. Return ONLY valid JSON, no explanation.

OCR TEXT:
{cleaned_text[:2000]}

Return this exact JSON structure (use null for missing fields):
{{
  "patient_name": "string or null",
  "hospital_name": "string or null",
  "bill_id": "string or null",
  "date": "DD/MM/YYYY or null",
  "total_amount": number or null,
  "room_charges": number or null,
  "doctor_fee": number or null,
  "medicine_charges": number or null,
  "other_charges": number or null,
  "line_items": [{{"description": "string", "amount": number}}] or []
}}

Rules:
- All amounts must be numbers (not strings)
- Remove commas from numbers (e.g. "1,50,000" → 150000)
- Return ONLY the JSON object, nothing else""",

        "discharge_summary": f"""You are an expert at extracting data from Indian hospital discharge summaries.

Extract fields from this OCR text. Return ONLY valid JSON.

OCR TEXT:
{cleaned_text[:2000]}

Return this exact JSON:
{{
  "patient_name": "string or null",
  "hospital_name": "string or null",
  "admission_date": "DD/MM/YYYY or null",
  "discharge_date": "DD/MM/YYYY or null",
  "diagnosis": "primary diagnosis string or null",
  "procedures": ["procedure1", "procedure2"] or [],
  "doctor_notes": "summary of doctor notes or null"
}}

Return ONLY the JSON object, nothing else.""",

        "prescription": f"""Extract prescription data from this OCR text. Return ONLY valid JSON.

OCR TEXT:
{cleaned_text[:1500]}

Return this exact JSON:
{{
  "patient_name": "string or null",
  "hospital_name": "string or null",
  "date": "DD/MM/YYYY or null",
  "medicines": [
    {{"name": "medicine name", "dosage": "dosage string", "duration": "duration string"}}
  ]
}}

Return ONLY the JSON object, nothing else.""",

        "aadhaar": f"""Extract Aadhaar card data from this OCR text. Return ONLY valid JSON.

OCR TEXT:
{cleaned_text[:1000]}

Return this exact JSON:
{{
  "name": "full name or null",
  "dob": "DD/MM/YYYY or null",
  "aadhaar_id": "12-digit number as string or null",
  "address": "full address or null",
  "gender": "Male/Female/Other or null"
}}

Return ONLY the JSON object, nothing else.""",
    }
    return prompts.get(doc_type, prompts["hospital_bill"])


# ── Regex Fallback ────────────────────────────────────────────────────────────

def _regex_extract(doc_type: str, raw_text: str) -> dict:
    """Extract fields using regex when LLM fails or misses fields."""
    text = raw_text

    def find(patterns: list) -> Optional[str]:
        for pat in patterns:
            m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
            if m:
                return m.group(1).strip()
        return None

    def find_amount(patterns: list) -> Optional[float]:
        """Find monetary amount — returns the LARGEST match to avoid picking qty/rate over total."""
        candidates = []
        for pat in patterns:
            for m in re.finditer(pat, text, re.IGNORECASE):
                try:
                    val = float(m.group(1).replace(",", "").replace(" ", ""))
                    if val >= 100:  # ignore quantities like 1, 7, 9 — real amounts are ≥ 100
                        candidates.append(val)
                except Exception:
                    pass
        return max(candidates) if candidates else None

    if doc_type == "hospital_bill":
        return {
            "patient_name":   find([
                r"patient\s*(?:name)?\s*[:\-]\s*([A-Za-z][A-Za-z .'-]{2,35}?)(?=\s*\n|\s*age|\s*date|\s*dob|\s*gender|\s*[0-9]|$)",
                r"patient\s*(?:name)?\s*[:\-]\s*([A-Za-z][A-Za-z .'-]{2,35})",
            ]),
            "hospital_name":  find([
                r"^([^\n]{5,60}(?:hospital|healthcare|medical|clinic|health|centre|center)[^\n]{0,40})",
                r"([^\n]{5,60}(?:hospital|healthcare|medical|clinic)[^\n]{0,20})",
            ]),
            "bill_id":        find([r"bill\s*(?:id|no|number)\s*[:\-]\s*([A-Z0-9\-/]{4,20})"]),
            "date":           find([r"date\s*[:\-]\s*([\d]{1,2}[/\-\.][\d]{1,2}[/\-\.][\d]{2,4})"]),
            "procedure":      find([
                r"procedure\s*[:\-]\s*([A-Za-z][A-Za-z\s]{3,40}?)(?=\s+duration|\s+\d|\n|$)",
                r"surgery\s*[:\-]\s*([A-Za-z][A-Za-z\s]{3,40}?)(?=\s+duration|\s+\d|\n|$)",
                r"operation\s*[:\-]\s*([A-Za-z][A-Za-z\s]{3,40}?)(?=\s+duration|\s+\d|\n|$)",
                r"treatment\s*[:\-]\s*([A-Za-z][A-Za-z\s]{3,40}?)(?=\s+duration|\s+\d|\n|$)",
            ]),
            "diagnosis":      find([
                r"diagnosis\s*[:\-]\s*([^\n]{5,100})",
                r"condition\s*[:\-]\s*([^\n]{5,100})",
            ]),
            "total_amount":   find_amount([
                r"total\s*rs\.?\s*([\d,]+)",
                r"total\s*amount\s*[:\-₹Rs\.]*\s*([\d,]+)",
                r"total\s*[:\-]\s*rs\.?\s*([\d,]+)",
                r"grand\s*total\s*[:\-₹Rs\.]*\s*([\d,]+)",
                r"net\s*amount\s*[:\-₹Rs\.]*\s*([\d,]+)",
                r"total\s*(?:payable|due)\s*[:\-₹Rs\.]*\s*([\d,]+)",
                r"(?:total|amount)\s*₹\s*([\d,]+)",
            ]),
            "room_charges":   find_amount([
                r"room\s*charges?\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"room\s*rent\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"room\s*charges?\s*\([\d\s\w]+\)\s*[\d]+\s*[\d,]+\s*([\d,]+)",
            ]),
            "doctor_fee":     find_amount([
                r"doctor[^\n]*?surgical[^\n]*?\s([\d,]{4,})\s*$",
                r"surgical\s*fee\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"consultant[^\n]*?\s([\d,]{4,})\s*$",
                r"doctor[^\n]*?\s([\d,]{5,})\s*$",
            ]),
            "ot_charges":     find_amount([
                r"operation\s*theatre[^\n]*?\s([\d,]{4,})\s*$",
                r"ot\s*charges?\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"theatre\s*charges?\s*[^\n]*?\s([\d,]{4,})\s*$",
            ]),
            "medicine_charges": find_amount([
                r"medicines?\s*&?\s*pharmacy\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"pharmacy\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"medicine\s*charges?\s*[^\n]*?\s([\d,]{4,})\s*$",
                r"drugs?\s*[^\n]*?\s([\d,]{4,})\s*$",
            ]),
            "other_charges":  None,
            "line_items":     [],
        }
    elif doc_type == "discharge_summary":
        return {
            "patient_name":   find([r"patient\s*name\s*[:\-]\s*([A-Za-z\s]{3,40})"]),
            "hospital_name":  find([r"([^\n]+(?:hospital|healthcare|medical)[^\n]*)"]),
            "admission_date": find([r"admission\s*date\s*[:\-]\s*([\d/\-\.]+)"]),
            "discharge_date": find([r"discharge\s*date\s*[:\-]\s*([\d/\-\.]+)"]),
            "diagnosis":      find([r"diagnosis\s*[:\-]\s*([^\n]{5,100})", r"final\s*diagnosis\s*[:\-]\s*([^\n]{5,100})"]),
            "procedures":     [],
            "doctor_notes":   find([r"doctor\s*notes?\s*[:\-]\s*([^\n]{10,200})"]),
        }
    elif doc_type == "prescription":
        return {
            "patient_name":  find([r"patient\s*name\s*[:\-]\s*([A-Za-z\s]{3,40})"]),
            "hospital_name": find([r"([^\n]+(?:hospital|clinic|medical)[^\n]*)"]),
            "date":          find([r"date\s*[:\-]\s*([\d/\-\.]+)"]),
            "medicines":     [],
        }
    elif doc_type == "aadhaar":
        aadhaar = find([r"(\d{4}\s+\d{4}\s+\d{4})", r"(\d{12})"])
        return {
            "name":       find([r"name\s*[:\-]\s*([A-Za-z\s]{3,40})"]),
            "dob":        find([r"dob\s*[:\-]\s*([\d/\-\.]+)", r"date\s*of\s*birth\s*[:\-]\s*([\d/\-\.]+)"]),
            "aadhaar_id": aadhaar.replace(" ", "") if aadhaar else None,
            "address":    find([r"address\s*[:\-]\s*([^\n]{10,200})"]),
            "gender":     find([r"(male|female|other)"]),
        }
    return {}


# ── Validator ──────────────────────────────────────────────────────────────────

def _validate_and_merge(
    doc_type:   str,
    llm_data:   dict,
    regex_data: dict,
    ocr_conf:   float,
) -> tuple[dict, dict]:
    """
    Validate + merge LLM and regex extractions.
    Returns (merged_data, field_detail_map) with source tracking.
    """
    schema  = SCHEMAS.get(doc_type, SCHEMAS["hospital_bill"])
    merged  = {}
    details = {}   # field-level: {value, source, confidence}

    for field, meta in schema.items():
        llm_val   = llm_data.get(field)
        regex_val = regex_data.get(field)

        # Normalize amounts
        if meta["type"] == "float":
            llm_val   = _normalize_amount(llm_val)
            regex_val = _normalize_amount(regex_val)

        # Type coercion for non-float
        if llm_val is not None and meta["type"] == "str":
            llm_val = str(llm_val) if not isinstance(llm_val, str) else llm_val
        if llm_val is not None and meta["type"] == "list":
            llm_val = llm_val if isinstance(llm_val, list) else []

        # Source selection with tracking
        if llm_val is not None and llm_val != "" and llm_val != [] and llm_val != 0.0:
            merged[field]  = llm_val
            field_conf     = round(min(0.95, ocr_conf + 0.05), 3)
            details[field] = {"value": llm_val, "source": "llm",   "confidence": field_conf}
        elif regex_val is not None and regex_val != "" and regex_val != []:
            merged[field]  = regex_val
            field_conf     = round(ocr_conf * 0.85, 3)
            details[field] = {"value": regex_val, "source": "regex", "confidence": field_conf}
        else:
            merged[field]  = None
            details[field] = {"value": None, "source": "missing", "confidence": 0.0}

    # Missing critical fields detection
    missing_critical = [
        f for f, m in schema.items()
        if m["required"] and merged.get(f) is None
    ]

    filled      = sum(1 for v in merged.values() if v is not None)
    total       = len(schema)
    required_ok = len(missing_critical) == 0
    overall     = round((filled / total) * ocr_conf, 3)

    details["_meta"] = {
        "fields_filled":      filled,
        "fields_total":       total,
        "required_fields_ok": required_ok,
        "missing_critical":   missing_critical,
        "overall_extraction": overall,
        "extraction_version": EXTRACTION_VERSION,
        "needs_manual_review": not required_ok,
    }

    return merged, details


# ── Main LLM Extraction ───────────────────────────────────────────────────────

async def extract_structured(
    claim_id:     str,
    doc_type:     str,
    raw_text:     str,
    cleaned_text: str,
    ocr_confidence: float,
) -> dict:
    """
    Phase 2 main function.
    Returns structured extraction with per-field confidence scores.
    """
    t_start  = time.monotonic()
    llm_data = {}
    fallback = False

    # 1. Try LLM extraction via gateway
    try:
        prompt = _build_prompt(doc_type, cleaned_text or raw_text)
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{LLM_GATEWAY_URL}/llm/generate",
                json={
                    "prompt":     prompt,
                    "claim_id":   claim_id,
                    "use_case":   "document_extraction",
                    "max_tokens": 600,
                },
            )
            resp.raise_for_status()
            data     = resp.json()
            raw_resp = data.get("text", "")
            fallback = data.get("fallback", False)

        # Parse JSON — strip markdown fences if present
        raw_resp = re.sub(r"```json\s*|\s*```", "", raw_resp).strip()
        m        = re.search(r"\{.*\}", raw_resp, re.DOTALL)
        if m:
            llm_data = json.loads(m.group())
        else:
            raise ValueError("No JSON found in LLM response")

    except Exception as e:
        print(f"[extraction] LLM failed for {claim_id}: {e} — using regex fallback")
        fallback = True

    # 2. Regex fallback extraction
    regex_data = _regex_extract(doc_type, raw_text)

    # 3. Merge + validate
    merged, field_confidence = _validate_and_merge(
        doc_type, llm_data, regex_data, ocr_confidence,
    )

    processing_ms = round((time.monotonic() - t_start) * 1000, 1)

    return {
        "document_type":     doc_type,
        "extracted_fields":  merged,
        "field_confidence":  field_confidence,
        "llm_used":          not fallback,
        "llm_fallback":      fallback,
        "processing_time_ms": processing_ms,
        "extraction_status": "complete" if field_confidence["_meta"]["required_fields_ok"] else "partial",
        "needs_manual_review": field_confidence["_meta"].get("needs_manual_review", False),
        "extraction_version": EXTRACTION_VERSION,
        "kafka_topic": "claim.parsed",
    }
