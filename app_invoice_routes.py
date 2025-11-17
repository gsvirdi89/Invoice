# app_invoice_routes.py
import os
import json
from flask import Blueprint, request, render_template, redirect, url_for, flash, current_app, send_from_directory
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from datetime import datetime
from models import db, User, InvoiceFile, InvoiceExtract# import your existing models
from ocr_utils import file_to_text, extract_invoice_fields

bp = Blueprint("invoice", __name__)

# configure uploads directory (ensure folder exists)
UPLOAD_FOLDER = os.path.join(os.getcwd(), "uploads", "invoices")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXT = {"pdf", "png", "jpg", "jpeg", "tiff"}

def allowed_file(filename):
    ext = filename.rsplit(".", 1)[-1].lower()
    return "." in filename and ext in ALLOWED_EXT

@bp.route("/invoice/upload", methods=["GET", "POST"])
@login_required
def upload_invoice():
    if request.method == "POST":
        f = request.files.get("file")
        if not f or f.filename == "":
            flash("No file selected", "danger")
            return redirect(request.url)

        if not allowed_file(f.filename):
            flash("File type not allowed", "danger")
            return redirect(request.url)

        fname = secure_filename(f.filename)
        ts = datetime.utcnow().strftime("%Y%m%d%H%M%S%f")
        save_name = f"{current_user.user_id}_{ts}_{fname}"
        save_path = os.path.join(UPLOAD_FOLDER, save_name)
        f.save(save_path)

        # Save file record
        inv_file = InvoiceFile(uploader_id=current_user.user_id, filename=fname, filepath=save_path)
        db.session.add(inv_file)
        db.session.flush()

        # OCR & parse synchronously (you can make async later)
        try:
            text = file_to_text(save_path)
            parsed = extract_invoice_fields(text)
        except Exception as e:
            parsed = {}
            current_app.logger.exception("OCR failed: %s", e)

        inv_extract = InvoiceExtract(
            invoice_file_id=inv_file.id,
            vendor_name=parsed.get("vendor_name"),
            invoice_number=parsed.get("invoice_number"),
            invoice_date=parsed.get("invoice_date"),
            subtotal=parsed.get("subtotal"),
            tax_percent=parsed.get("tax"),
            total_amount=parsed.get("total"),
            items_text=json.dumps(parsed.get("items", [])),
            stage="Uploaded",
            assigned_to_id=None
        )
        db.session.add(inv_extract)
        db.session.commit()

        flash("Invoice uploaded and parsed — review on dashboard", "success")
        return redirect(url_for("invoice.dashboard"))

    return render_template("invoice_upload.html")

@bp.route("/invoice/uploads/<int:file_id>")
@login_required
def serve_invoice_file(file_id):
    invf = InvoiceFile.query.get_or_404(file_id)
    # serve the file (careful with production; use Nginx/secure storage)
    return send_from_directory(os.path.dirname(invf.filepath), os.path.basename(invf.filepath), as_attachment=False)

@bp.route("/invoice/dashboard")
@login_required
def dashboard():
    # show invoices; accounts see all, other see uploaded or assigned ones
    role = getattr(current_user, "role_id", None)
    # Example: role_id 3 => accountant; adjust as per your roles
    if role == 3:  # accountant
        extracts = InvoiceExtract.query.order_by(InvoiceExtract.created_at.desc()).all()
    else:
        extracts = InvoiceExtract.query.filter(
            (InvoiceExtract.invoice_file.has(uploader_id=current_user.user_id)) |
            (InvoiceExtract.assigned_to_id == current_user.user_id)
        ).order_by(InvoiceExtract.created_at.desc()).all()

    return render_template("invoice_dashboard.html", extracts=extracts)

@bp.route("/invoice/<int:inv_id>")
@login_required
def view_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    items = json.loads(inv.items_text or "[]")
    return render_template("invoice_view.html", inv=inv, items=items)

@bp.route("/invoice/<int:inv_id>/set_stage", methods=["POST"])
@login_required
def set_stage(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    new_stage = request.form.get("stage")
    # permissions: only certain roles can set to certain stages
    # implement your role checks here
    inv.stage = new_stage
    # optional: assign to a user
    assigned_to = request.form.get("assigned_to")
    if assigned_to:
        inv.assigned_to_id = int(assigned_to)
    db.session.commit()
    flash("Stage updated", "success")
    return redirect(url_for("invoice.view_invoice", inv_id=inv.id))

@bp.route("/invoice/<int:inv_id>/delete", methods=["POST"])
@login_required
def delete_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    # Only accountants/admin can delete; check role
    if current_user.role_id != 3:  # example role check
        flash("Not authorized", "danger")
        return redirect(url_for("invoice.view_invoice", inv_id=inv_id))
    # delete file
    try:
        os.remove(inv.invoice_file.filepath)
    except Exception:
        current_app.logger.exception("Remove file error")
    # delete records
    db.session.delete(inv.invoice_file)
    db.session.delete(inv)
    db.session.commit()
    flash("Invoice deleted", "success")
    return redirect(url_for("invoice.dashboard"))
