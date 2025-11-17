# test_parser.py
import sys
import json
from ocr_utils import file_to_text, extract_invoice_fields

# optionally set POPPLER_PATH if on Windows and poppler not on PATH
POPPLER_PATH = r"C:\poppler\Library\bin"  # change to your poppler path or None

if len(sys.argv) < 2:
    print("Usage: python test_parser.py <file.pdf|file.jpg>")
    sys.exit(1)

fp = sys.argv[1]
print("Running OCR (this may take a while for PDFs)...")
text = file_to_text(fp, poppler_path=POPPLER_PATH)
print("\n--- RAW OCR (first 3000 chars) ---\n")
print(text[:3000])
print("\n--- Parsed fields ---\n")
res = extract_invoice_fields(text, debug=True)
print(json.dumps(res, indent=2))
