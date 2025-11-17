# models_invoice.py (or append to your existing models.py)
from datetime import datetime
from your_app import db  # or from models import db depending on structure
# If using existing project, import db same way you do for other models

class InvoiceFile(db.Model):
    __tablename__ = "Invoice_File"
    id = db.Column(db.Integer, primary_key=True)
    uploader_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    filepath = db.Column(db.String(500), nullable=False)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)

    uploader = db.relationship("User")

class InvoiceExtract(db.Model):
    __tablename__ = "Invoice_Extract"
    id = db.Column(db.Integer, primary_key=True)
    invoice_file_id = db.Column(db.Integer, db.ForeignKey("Invoice_File.id"), nullable=False)
    vendor_name = db.Column(db.String(255))
    invoice_number = db.Column(db.String(100), index=True)
    invoice_date = db.Column(db.Date)
    subtotal = db.Column(db.Numeric(12, 2))
    tax_percent = db.Column(db.Numeric(6, 2))
    total_amount = db.Column(db.Numeric(12, 2))
    items_text = db.Column(db.Text)   # JSON text of items
    stage = db.Column(db.Enum("Uploaded","Item Check","Budget Check","Approval","Approved","Rejected"), default="Uploaded")
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    invoice_file = db.relationship("InvoiceFile")
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
