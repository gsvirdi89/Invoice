# ocr_utils.py
import re
import pytesseract
from PIL import Image
from pdf2image import convert_from_path
from dateutil import parser as dateparser
import logging

# Path to Tesseract executable (update for Windows if needed)
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# ---------- Regex helpers ----------
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")

DATE_PATTERNS = [
    r"invoice\s*date[:\s]*([0-3]?\d[\/\-\.\.][0-1]?\d[\/\-\.\.]\d{2,4})",
    r"date[:\s]*([0-3]?\d[\/\-\.\.][0-1]?\d[\/\-\.\.]\d{2,4})",
]

TOTAL_PATTERNS = [
    r"grand\s*total[:\s]*([0-9\.,]+)",
    r"total\s*amount[:\s]*([0-9\.,]+)",
    r"amount\s*due[:\s]*([0-9\.,]+)",
    r"total[:\s]*([0-9\.,]+)$",
]

TAX_PATTERNS = [
    r"tax[:\s]*([0-9\.,]+)%?",
    r"vat[:\s]*([0-9\.,]+)%?",
]

LINE_BLACKLIST_KEYWORDS = [
    "mobile", "phone", "tel", "email", "address", "gst", "pan", "customer", "ship to",
    "billing", "state", "zip", "pincode"
]

GSTIN_PATTERN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z\d\b")

# ---------- OCR helpers ----------
def pdf_to_images(pdf_path, poppler_path=None):
    if poppler_path:
        return convert_from_path(pdf_path, dpi=200, poppler_path=poppler_path)
    else:
        return convert_from_path(pdf_path, dpi=200)

def image_to_text(img):
    return pytesseract.image_to_string(img, lang="eng")

def file_to_text(file_path, poppler_path=None):
    if file_path.lower().endswith(".pdf"):
        pages = pdf_to_images(file_path, poppler_path=poppler_path)
        return "\n\n".join(image_to_text(p) for p in pages)
    else:
        im = Image.open(file_path)
        return image_to_text(im)

def try_parse_float(s):
    if not s:
        return None
    try:
        return float(s.replace(",", "").strip())
    except Exception:
        return None

def is_date_like(tok):
    tok = tok.strip()
    if re.match(r"^[0-3]?\d[\/\-\.\.][0-1]?\d[\/\-\.\.]\d{2,4}$", tok):
        return True
    try:
        dateparser.parse(tok, dayfirst=True)
        return True
    except Exception:
        return False

def normalize_alnum(tok):
    return re.sub(r"[^A-Za-z0-9]", "", tok).upper()

# ---------- Main extraction ----------

def extract_invoice_fields(text, debug=False):
    out = {
        "vendor_name": None,
        "vendor_gst": None,
        "invoice_number": None,
        "invoice_date": None,
        "subtotal": None,
        "tax": None,
        "total": None,
        "items": [],
    }

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    debug_info = {"ocr_head": lines[:20], "candidates": []}

    # ---------- INVOICE NUMBER ----------
    inv_number = None
    inv_keywords = ["invoice", "inv", "bill"]
    inv_pattern = r"(?:no|number|#|ref)?[:\-\s]*([A-Z0-9\/\-\._]{3,40})"
    for ln in lines:
        if any(k in ln.lower() for k in inv_keywords):
            m = re.search(inv_pattern, ln, re.IGNORECASE)
            if m:
                cand = m.group(1).strip()
                if re.search(r"\d", cand) and not re.match(r"^[A-Z]\-\d{2,4}$", cand, flags=re.IGNORECASE):
                    inv_number = re.sub(r"[^\w\-/\.]", "", cand).upper()
                    break
    # fallback: first alphanumeric with digit, 5–20 chars
    if not inv_number:
        candidates = re.findall(r"[A-Z0-9\/\.\-]{5,20}", text, re.IGNORECASE)
        for c in candidates:
            if re.search(r"\d", c) and not re.match(r"^[A-Z]\-\d{2,4}$", c, flags=re.IGNORECASE):
                inv_number = c.upper()
                break
    out["invoice_number"] = inv_number

    # ---------- INVOICE DATE ----------
    inv_date = None
    date_keywords = ["date", "invoice date", "bill date"]
    for ln in lines:
        if any(k in ln.lower() for k in date_keywords):
            m = re.search(r"([0-3]?\d[\/\-\.\.][0-1]?\d[\/\-\.\.]\d{2,4})", ln)
            if m:
                try:
                    dt = dateparser.parse(m.group(1), dayfirst=True)
                    inv_date = dt.strftime("%Y-%m-%d")
                except Exception:
                    inv_date = m.group(1)
                break
    if not inv_date:
        for ln in lines[:50]:
            toks = re.findall(r"[0-3]?\d[\/\-\.\.][0-1]?\d[\/\-\.\.]\d{2,4}", ln)
            if toks:
                try:
                    dt = dateparser.parse(toks[0], dayfirst=True)
                    inv_date = dt.strftime("%Y-%m-%d")
                except Exception:
                    inv_date = toks[0]
                break
    out["invoice_date"] = inv_date

    # ---------- GSTIN ----------
    gst_candidate = None
    for ln in lines:
        if "gst" in ln.lower():
            m = re.search(r"([0-9A-Z]{15})", ln.replace(" ", ""), flags=re.IGNORECASE)
            if m:
                gst_candidate = m.group(1).upper()
                break
    if not gst_candidate:
        GST_FUZZY = re.compile(r"\b\d{2}[A-Z0-9]{5}\d{4}[A-Z0-9][A-Z0-9]Z\d\b", re.IGNORECASE)
        matches = GST_FUZZY.findall(text.replace(" ", ""))
        if matches:
            gst_candidate = matches[0].upper()
    if gst_candidate:
        gst_candidate = (
            gst_candidate.replace("O", "0")
            .replace("I", "1")
            .replace(" ", "")
            .strip()
        )
    out["vendor_gst"] = gst_candidate

    # ---------- TOTAL ----------
    total_val = None
    for p in TOTAL_PATTERNS:
        m = re.search(p, text, flags=re.IGNORECASE | re.MULTILINE)
        if m:
            v = try_parse_float(m.group(1))
            if v is not None:
                total_val = v
                break
    if total_val is None:
        # fallback: max float in doc
        nums = [try_parse_float(n) for n in re.findall(r"\d[\d,]*\.\d{2}", text)]
        nums = [n for n in nums if n]
        if nums:
            total_val = max(nums)
    out["total"] = total_val

    # ---------- TAX ----------
    for p in TAX_PATTERNS:
        m = re.search(p, text, flags=re.IGNORECASE)
        if m:
            out["tax"] = try_parse_float(m.group(1))
            break

    # ---------- ITEMS ----------
    items = []
    for ln in lines:
        if re.search(r"\d{1,3}(?:[,\d]{1,3})?\.\d{2}", ln):
            items.append({"line": ln})
    out["items"] = items[:100]

    # ---------- VENDOR NAME ----------
    vendor = None
    for i, ln in enumerate(lines[:15]):
        if "invoice" in ln.lower():
            if i > 0:
                vendor = lines[max(0, i - 1)]
            break
    if not vendor and lines:
        vendor = lines[0]
    if vendor:
        vendor = vendor.replace("INVOICE", "").strip()
    out["vendor_name"] = vendor

    if debug:
        debug_info["final_invoice"] = out["invoice_number"]
        debug_info["final_gst"] = out["vendor_gst"]
        debug_info["final_total"] = out["total"]
        out["_debug"] = debug_info

    return out
