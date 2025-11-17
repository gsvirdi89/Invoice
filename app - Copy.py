import os
import json
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, current_app, send_from_directory
from flask_login import login_required, current_user, LoginManager, login_user, logout_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask_migrate import Migrate

# ✅ Import models + db
from models import db, User, Vendor, Client, Order, OrderItem, InvoiceFile, InvoiceExtract
from config import Config
from ocr_utils import file_to_text, extract_invoice_fields


# -----------------
# App setup
# -----------------
app = Flask(__name__)
app.config.from_object(Config)

db.init_app(app)
migrate = Migrate(app, db)

login_manager = LoginManager(app)
login_manager.login_view = "login"  # redirects to /login when not logged in

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# -----------------
# Helper functions
# -----------------
def get_financial_year(date):
    """Return financial year string like 2025-26."""
    if date.month >= 4:
        return f"{date.year}-{str(date.year + 1)[-2:]}"
    else:
        return f"{date.year-1}-{str(date.year)[-2:]}"


def generate_order_number(order_type, client_code):
    today = datetime.today()
    fy_start = today.year if today.month >= 4 else today.year - 1
    fy_end = fy_start + 1
    fy_label = f"{fy_start}-{str(fy_end)[-2:]}"

    prefix = "PO" if order_type == "Purchase" else "SO"

    count = (
        Order.query.filter(
            Order.order_type == order_type,
            Order.order_number.like(f"{prefix}_{client_code}#{fy_label}%"),
            Order.created_at >= datetime(fy_start, 4, 1),
            Order.created_at <= datetime(fy_end, 3, 31),
        ).count()
        + 1
    )
    return f"{prefix}_{client_code}#{fy_label}/{count:04d}"


# -----------------
# Invoice Routes (was app_invoice_routes.py)
# -----------------
UPLOAD_FOLDER = os.path.join(os.getcwd(), "uploads", "invoices")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXT = {"pdf", "png", "jpg", "jpeg", "tiff"}

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[-1].lower() in ALLOWED_EXT


@app.route("/invoice/upload", methods=["GET", "POST"])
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

        # OCR + parse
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
        return redirect(url_for("dashboard_invoices"))

    return render_template("invoice_upload.html")


@app.route("/invoice/uploads/<int:file_id>")
@login_required
def serve_invoice_file(file_id):
    invf = InvoiceFile.query.get_or_404(file_id)
    return send_from_directory(os.path.dirname(invf.filepath), os.path.basename(invf.filepath), as_attachment=False)


@app.route("/invoice/dashboard")
@login_required
def dashboard_invoices():
    role = getattr(current_user, "role_id", None)
    if role == 3:  # accountant
        extracts = InvoiceExtract.query.order_by(InvoiceExtract.created_at.desc()).all()
    else:
        extracts = InvoiceExtract.query.filter(
            (InvoiceExtract.invoice_file.has(uploader_id=current_user.user_id)) |
            (InvoiceExtract.assigned_to_id == current_user.user_id)
        ).order_by(InvoiceExtract.created_at.desc()).all()

    return render_template("invoice_dashboard.html", extracts=extracts)


@app.route("/invoice/<int:inv_id>")
@login_required
def view_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    items = json.loads(inv.items_text or "[]")
    return render_template("invoice_view.html", inv=inv, items=items)


@app.route("/invoice/<int:inv_id>/set_stage", methods=["POST"])
@login_required
def set_stage(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    new_stage = request.form.get("stage")
    inv.stage = new_stage
    assigned_to = request.form.get("assigned_to")
    if assigned_to:
        inv.assigned_to_id = int(assigned_to)
    db.session.commit()
    flash("Stage updated", "success")
    return redirect(url_for("view_invoice", inv_id=inv.id))


@app.route("/invoice/<int:inv_id>/delete", methods=["POST"])
@login_required
def delete_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)
    if current_user.role_id != 3:  # example: only accountants
        flash("Not authorized", "danger")
        return redirect(url_for("view_invoice", inv_id=inv_id))
    try:
        os.remove(inv.invoice_file.filepath)
    except Exception:
        current_app.logger.exception("Remove file error")
    db.session.delete(inv.invoice_file)
    db.session.delete(inv)
    db.session.commit()
    flash("Invoice deleted", "success")
    return redirect(url_for("dashboard_invoices"))


# -----------------
# Existing App Routes (login, orders, users, vendors, clients)
# -----------------
# (Keep your login/logout/dashboard/orders/etc code here — unchanged from your current file)
# -----------------

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
