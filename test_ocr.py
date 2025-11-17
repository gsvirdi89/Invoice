from ocr_utils import extract_text_from_image, extract_text_from_pdf

# Test image
print("IMAGE OCR:")
print(extract_text_from_image(r"C:\Users\gsvir\web\invoices\Sunlord-Sep03_001.png"))


# Test PDF
print("\nPDF OCR:")
print(extract_text_from_pdf(r"C:\Users\gsvir\web\invoices\OST-Aug01.pdf"))
