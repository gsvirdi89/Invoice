import os
import json
import csv
import io
from datetime import datetime, date 
from flask import Flask, render_template, request, redirect, url_for, flash, current_app, send_from_directory, send_file, Response, jsonify
from flask_login import login_required, current_user, LoginManager, login_user, logout_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask_migrate import Migrate
from app_invoice_routes import bp as invoice_bp
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet

# ✅ Import models + db
from models import db, User, Vendor, Client, Order, OrderItem, InvoiceFile, InvoiceExtract, InvoiceSupportFile,  Payment, TDSRegister, ClientInvoice, AuditLog, ClientInvoiceItem, InvoiceStageHistory, ClientInvoiceForm, vendor_invoice_choices, BatchInvoice, PaymentBatch
from config import Config
from ocr_utils import file_to_text, extract_invoice_fields


# -----------------
# App setup
# -----------------
app = Flask(__name__)
app.config.from_object(Config)

app.register_blueprint(invoice_bp, url_prefix="/invoice")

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

# ✅ add this block right after you define UPLOAD_FOLDER:
app.config["INVOICE_UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["SUPPORT_UPLOAD_FOLDER"] = os.path.join(UPLOAD_FOLDER, "support")
os.makedirs(app.config["SUPPORT_UPLOAD_FOLDER"], exist_ok=True)

ALLOWED_EXT = {"pdf", "png", "jpg", "jpeg", "tiff"}

app.config['UPLOAD_FOLDER'] = os.path.join(os.getcwd(), 'uploads')
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[-1].lower() in ALLOWED_EXT

@app.route("/vendors/create-ajax", methods=["POST"])
@login_required
def create_vendor_ajax():
    vendor = Vendor(
        vendor_name=request.form["vendor_name"],
        contact_person=request.form.get("contact_person"),
        email=request.form.get("email"),
        phone=request.form.get("phone"),
        address=request.form.get("address"),
    )
    db.session.add(vendor)
    db.session.commit()
    return {"id": vendor.vendor_id, "name": vendor.vendor_name}

@app.route("/clients/create-ajax", methods=["POST"])
@login_required
def create_client_ajax():
    client = Client(
        client_name=request.form["client_name"],
        contact_person=request.form.get("contact_person"),
        email=request.form.get("email"),
        phone=request.form.get("phone"),
        address=request.form.get("address"),
    )
    db.session.add(client)
    db.session.commit()
    return {"id": client.client_id, "name": client.client_name}

@app.route("/invoice/upload", methods=["GET", "POST"])
@login_required
def upload_invoice():
    vendors = Vendor.query.all()
    clients = Client.query.all()

    today_str = date.today().strftime("%Y-%m-%d")  # for HTML max attr

    if request.method == "POST":
        # --- 1. Order creation ---
        order_selection = request.form.get("order_selection")   # purchase / service
        order_type = "Purchase" if order_selection == "purchase" else "Service"

        client_id = request.form.get("client_id")
        client = Client.query.get(client_id)
        client_code = client.client_name[:3].upper() if client else "XXX"

         # ✅ Parse and validate order date
        try:
            order_date = datetime.strptime(
                request.form.get("order_date"), "%Y-%m-%d"
            ).date()
        except ValueError:
            flash("Invalid order date format", "danger")
            return redirect(request.url)

        if order_date > date.today():
            flash("Order date cannot be in the future", "danger")
            return redirect(request.url)

        order_number = generate_order_number(order_type, client_code)

        # Invoice Value (required manual entry)
        try:
            invoice_value = float(request.form["invoice_value"])
            if invoice_value <= 0:
                flash("Invoice value must be greater than 0", "danger")
                return redirect(request.url)
        except (ValueError, KeyError):
            flash("Invalid invoice value", "danger")
            return redirect(request.url)

        # Expected Delivery
        expected_delivery_str = request.form.get("expected_delivery")
        expected_delivery = None
        if expected_delivery_str:
            try:
                expected_delivery = datetime.strptime(expected_delivery_str, "%Y-%m-%d").date()
            except ValueError:
                flash("Invalid delivery date format", "danger")

        # Ship To (multiple checkboxes → comma-separated string)
        ship_to_choices = request.form.getlist("ship_to")  # ✅ getlist for checkboxes
        ship_to_value = ", ".join(ship_to_choices) if ship_to_choices else None

        new_order = Order(
            order_number=order_number,
            order_type=order_type,
            order_date=order_date,
            vendor_id=request.form.get("vendor_id"),
            client_id=client_id,
            order_value=invoice_value,
            order_by=current_user.user_id,
            approved_by=None,
            expected_delivery=expected_delivery,
            service_description=None if order_type == "Purchase" else "",
            status="Unapproved",
            order_category=request.form.get("order_type"),  # reuse Order Type dropdown
            ship_to=request.form.get("ship_to"),
        )
        db.session.add(new_order)
        db.session.flush()  # get new_order.order_id

        # --- 2. Upload Invoice file ---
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
        save_path = os.path.join(app.config["INVOICE_UPLOAD_FOLDER"], save_name)
        f.save(save_path)

        inv_file = InvoiceFile(
            uploader_id=current_user.user_id,
            filename=fname,
            filepath=save_path
        )
        db.session.add(inv_file)
        db.session.flush()

        # --- 3. OCR Parsing (optional) ---
        try:
            text = file_to_text(save_path)
            parsed = extract_invoice_fields(text)
        except Exception as e:
            parsed = {}
            current_app.logger.exception("OCR failed: %s", e)

        # --- 4. Normalise values ---
        # clamp tax percent to avoid impossible values
        tax_value = parsed.get("tax")
        try:
            if tax_value is not None:
                tax_value = float(tax_value)
                if tax_value > 100:  # unrealistic percent
                    tax_value = None
        except Exception:
            tax_value = None

        # invoice no & date from form or OCR fallback
        invoice_no = request.form.get("invoice_no") or parsed.get("invoice_number")
        invoice_date = request.form.get("invoice_date") or parsed.get("invoice_date")
        is_recurring = bool(request.form.get("is_recurring"))

        inv_extract = InvoiceExtract(
            invoice_file_id=inv_file.id,
            invoice_number=invoice_no,
            invoice_date=invoice_date,
            subtotal=parsed.get("subtotal"),
            tax_percent=tax_value,
            total_amount=invoice_value,
            vendor_gst=parsed.get("vendor_gst"),  # ✅ OCR GST
            items_text=json.dumps(parsed.get("items", [])),
            stage="Billing" if is_recurring else "Activity",
            is_recurring=is_recurring,
            assigned_to_id=current_user.user_id,
            order_id=new_order.order_id  # if creating order + invoice together
        )

        db.session.add(inv_extract)
        db.session.commit()

        flash(f"Order {order_number} created & invoice uploaded!", "success")
        return redirect(url_for("dashboard_invoices"))

    return render_template("invoice_upload.html", vendors=vendors, clients=clients, current_date=today_str)


@app.route("/invoice/dashboard")
@login_required
def dashboard_invoices():
    if current_user.is_accountant:
        # ✅ Accountant sees ALL invoices
        extracts = (
            InvoiceExtract.query
            .order_by(InvoiceExtract.created_at.desc())
            .all()
        )

    elif current_user.role.role_name == "Budget":
        # ✅ Budget role sees:
        #   - All invoices waiting for Budget review
        #   - Plus any invoices they uploaded
        extracts = (
            InvoiceExtract.query
            .filter(
                (InvoiceExtract.stage.in_(["Budget", "Re-Activity"]))
                | (InvoiceExtract.invoice_file.has(uploader_id=current_user.user_id))
            )
            .order_by(InvoiceExtract.created_at.desc())
            .all()
        )

    else:
        # ✅ Normal user sees only their uploads
        extracts = (
            InvoiceExtract.query
            .filter(InvoiceExtract.invoice_file.has(uploader_id=current_user.user_id))
            .order_by(InvoiceExtract.created_at.desc())
            .all()
        )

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
    comment = request.form.get("comment", "").strip()

    # --- permission logic unchanged ---
    if current_user.is_accountant or current_user.role.role_name == "Budget":
        allowed = True
    elif inv.stage == "Activity" and new_stage == "Budget":
        allowed = True
    else:
        allowed = False

    if not allowed:
        flash("You are not allowed to change this stage", "danger")
        return redirect(url_for("view_invoice", inv_id=inv.id))

    # --- Stage update rules ---
    if new_stage == "Billing" and inv.stage == "Budget":
        inv.stage = "Submitted for Payment"
        flash("Invoice submitted for approval before Billing", "info")

    elif new_stage == "Paid":
        if not current_user.is_accountant:
            flash("Only accountants can mark invoice as Paid", "danger")
            return redirect(url_for("view_invoice", inv_id=inv.id))
        inv.stage = "Paid"

    else:
        inv.stage = new_stage
        # optional: still keep old comment fields if you want
        if new_stage == "Activity":
            inv.activity_comment = comment
        elif new_stage == "Budget":
            inv.budget_comment = comment
        elif new_stage == "Billing":
            inv.billing_comment = comment

    # 🟢 record stage change history
    history = InvoiceStageHistory(
        invoice_id=inv.id,
        stage=inv.stage,
        comment=comment,
        changed_by_id=current_user.user_id
    )
    db.session.add(history)

    # Optional reassignment
    assigned_to = request.form.get("assigned_to")
    if assigned_to:
        inv.assigned_to_id = int(assigned_to)

    db.session.commit()
    return redirect(url_for("view_invoice", inv_id=inv.id))



from datetime import datetime

@app.route("/invoice/<int:inv_id>/delete", methods=["POST"])
@login_required
def delete_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)

    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("view_invoice", inv_id=inv_id))

    # remove file if exists
    try:
        if inv.invoice_file and os.path.exists(inv.invoice_file.filepath):
            os.remove(inv.invoice_file.filepath)
    except Exception:
        current_app.logger.exception("Error removing invoice file")

    # log before delete
    audit = AuditLog(
        entity_type="invoice",
        entity_id=inv.id,
        user_id=current_user.user_id,
        action="delete",
        timestamp=datetime.utcnow(),
        old_values={"invoice": inv.to_dict() if hasattr(inv, "to_dict") else None},
        new_values=None,
    )
    db.session.add(audit)

    if inv.invoice_file:
        db.session.delete(inv.invoice_file)

    db.session.delete(inv)
    db.session.commit()

    flash("Invoice deleted", "success")
    return redirect(url_for("dashboard_invoices")) 


@app.route("/invoice/<int:inv_id>/upload_support", methods=["POST"])
@login_required
def upload_support(inv_id):
    invoice = InvoiceExtract.query.get_or_404(inv_id)

    if not (current_user.user_id == invoice.assigned_to_id or current_user.is_accountant):
        flash("You don’t have permission to upload support files for this invoice.", "danger")
        return redirect(url_for("view_invoice", inv_id=inv_id))

    files = request.files.getlist("support_files")
    for file in files:
        if file and file.filename:
            filename = secure_filename(file.filename)
            save_path = os.path.join(app.config["SUPPORT_UPLOAD_FOLDER"], filename)
            file.save(save_path)

            sup = InvoiceSupportFile(
                invoice_id=inv_id,
                filename=filename,
                filepath=save_path,
                uploaded_by=current_user.user_id
            )
            db.session.add(sup)

    db.session.commit()
    flash("Support files uploaded successfully!", "success")
    return redirect(url_for("view_invoice", inv_id=inv_id))


@app.route("/invoice/<int:inv_id>/support_files")
@login_required
def list_support_files(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)   # ✅ use the correct model
    files = inv.support_files
    return render_template("partials/support_files_list.html", files=files)


@app.route("/support/<int:file_id>")
@login_required
def serve_support_file(file_id):
    sup = InvoiceSupportFile.query.get_or_404(file_id)
    return send_file(sup.filepath, as_attachment=False)


# -----------------
# Order Routes
# -----------------
@app.route("/")
def index():
     if not current_user.is_authenticated:
        return redirect(url_for("login"))
        return redirect(url_for("dashboard"))


from flask_login import login_user

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]

        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password_hash, password):
            login_user(user)  # ✅ Flask-Login handles session now
            flash("Login successful!", "success")
            return redirect(request.args.get("next") or url_for("dashboard"))
        else:
            flash("Invalid username or password", "danger")

    return render_template("login.html")


from flask_login import logout_user

@app.route("/logout")
@login_required
def logout():
    logout_user()   # ✅ Flask-Login clears session
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    orders = Order.query.all()
    pending_orders = [o for o in orders if o.status == "Unapproved"]
    approved_orders = [o for o in orders if o.status == "Approved"]

    return render_template(
        "dashboard.html",
        total_orders=len(orders),
        pending_orders=len(pending_orders),
        approved_orders=len(approved_orders),
    )


@app.route("/orders")
@login_required
def orders_list():
    filter_status = request.args.get("status", "all")

    if filter_status == "Unapproved":
        orders = Order.query.filter_by(status="Unapproved").all()
    elif filter_status == "Approved":
        orders = Order.query.filter_by(status="Approved").all()
    elif filter_status == "Closed":
        orders = Order.query.filter_by(status="Closed").all()
    else:
        orders = Order.query.all()

    return render_template("orders_list.html", orders=orders, filter_status=filter_status)


@app.route("/orders/<int:order_id>")
def order_view(order_id):
    order = Order.query.get(order_id)
    if not order:
        return "Order not found", 404
    return render_template("order_view.html", order=order)


@app.route("/users")
def users_list():
    users = User.query.all()
    return render_template("users_list.html", users=users)


@app.route("/users/create", methods=["GET", "POST"])
def create_user():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        role_id = request.form.get("role_id")  # from Role_Mst table

        # ✅ Hash password before saving
        hashed_pw = generate_password_hash(password)

        new_user = User(
            username=username,
            password_hash=hashed_pw,
            role_id=role_id,
            full_name=request.form.get("full_name"),
            email=request.form.get("email"),
            is_active=True,
        )
        db.session.add(new_user)
        db.session.commit()

        flash("✅ User created successfully", "success")
        return redirect(url_for("users_list"))

    return render_template("create_user.html")


@app.route("/create_order", methods=["GET", "POST"])
def create_order():
    vendors = Vendor.query.all()
    clients = Client.query.all()
    users = User.query.all()

    if request.method == "POST":
        # Basic order info
        order_selection = request.form.get("order_selection")  # purchase/service
        order_type = "Purchase" if order_selection == "purchase" else "Service"

        order_category = request.form.get("order_category")
        order_date = datetime.strptime(request.form.get("order_date"), "%Y-%m-%d")
        vendor_id = request.form.get("vendor_id")
        client_id = request.form.get("client_id")
        order_value = request.form.get("order_value") or 0.0
        order_by = request.form.get("order_by_user")
        approved_by = request.form.get("approved_by_user")
        expected_delivery = request.form.get("expected_delivery_date")
        ship_to = request.form.get("ship_to")

        # Fetch client for order number generation
        client = Client.query.get(client_id)
        client_code = client.client_name[:3].upper() if client else "XXX"
        order_number = generate_order_number(order_type, client_code)

        # Create the order
        new_order = Order(
            order_number=order_number,
            order_type=order_type,
            order_date=order_date,
            vendor_id=vendor_id,
            client_id=client_id,
            order_value=order_value,
            order_by=order_by,
            approved_by=approved_by,
            expected_delivery=expected_delivery,
            service_description=request.form.get("service_description") if order_type == "Service" else None,
            status="Unapproved",
            order_category=order_category,
            ship_to=ship_to
        )

        db.session.add(new_order)
        db.session.flush()  # get new_order.order_id for items

        # Handle purchase order items
        if order_type == "Purchase":
            item_names = request.form.getlist("item_name[]")
            unit_rates = request.form.getlist("unit_rate[]")
            quantities = request.form.getlist("quantity[]")
            order_dates = request.form.getlist("item_order_date[]")
            delivery_dates = request.form.getlist("item_delivery_date[]")

            for i in range(len(item_names)):
                if not item_names[i].strip():
                    continue
                item = OrderItem(
                    order_id=new_order.order_id,
                    item_name=item_names[i],
                    unit_rate=float(unit_rates[i]),
                    quantity=int(quantities[i]),
                    order_date=datetime.strptime(order_dates[i], "%Y-%m-%d"),
                    delivery_date=datetime.strptime(delivery_dates[i], "%Y-%m-%d")
                )
                db.session.add(item)

        db.session.commit()
        flash(f"Order {order_number} created successfully!", "success")
        return redirect(url_for("orders_list"))

    return render_template("create_order.html", vendors=vendors, clients=clients, users=users)


@app.route("/approve_order/<int:order_id>", methods=["POST"])
@login_required
def approve_order(order_id):
    order = Order.query.get_or_404(order_id)

    if current_user.id != order.approved_by:
        flash("You are not authorized to approve this order.", "danger")
        return redirect(url_for("orders_list"))

    order.status = "Approved"
    db.session.commit()
    flash("Order approved successfully!", "success")
    return redirect(url_for("orders_list", status="Approved"))

@app.route("/vendors")
def vendors_list():
    vendors = Vendor.query.all()
    return render_template("vendors_list.html", vendors=vendors)

@app.route("/vendors/create", methods=["GET", "POST"])
def create_vendor():
    if request.method == "POST":
        vendor = Vendor(
            vendor_name=request.form["vendor_name"],
            pan_no=request.form.get("pan_no"),
            gst_no=request.form.get("gst_no"),
            bank_account_no=request.form.get("bank_account_no"),
            ifsc_code=request.form.get("ifsc_code"),
            tds_category=request.form.get("tds_category"),
            contact_person=request.form.get("contact_person"),
            email=request.form.get("email"),
            phone=request.form.get("phone"),
            address=request.form.get("address"),
        )
        db.session.add(vendor)
        db.session.commit()
        flash("✅ Vendor added successfully!", "success")
        return redirect(url_for("vendors_list"))

    return render_template("create_vendor.html")


# -----------------
# Client Routes
# -----------------
@app.route("/clients")
def clients_list():
    clients = Client.query.all()
    return render_template("clients_list.html", clients=clients)

@app.route("/clients/create", methods=["GET", "POST"])
def create_client():
    if request.method == "POST":
        client = Client(
            client_name=request.form["client_name"],
            contact_person=request.form.get("contact_person"),
            email=request.form.get("email"),
            phone=request.form.get("phone"),
            address=request.form.get("address"),
        )
        db.session.add(client)
        db.session.commit()
        flash("✅ Client added successfully!", "success")
        return redirect(url_for("clients_list"))

    return render_template("create_client.html")

@app.route("/invoice/<int:inv_id>/apply_tds", methods=["POST"])
@login_required
def apply_tds(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)

    if not current_user.is_accountant:
        flash("Only accountants can apply TDS", "danger")
        return redirect(url_for("view_invoice", inv_id=inv.id))

    try:
        tds_rate = float(request.form.get("tds_rate", 0))
    except ValueError:
        tds_rate = 0

    # calculate TDS
    tds_amount = (inv.total_amount or 0) * tds_rate / 100

    # update invoice values
    inv.tds_rate = tds_rate
    inv.tds_amount = tds_amount
    inv.net_amount_payable = (inv.total_amount or 0) - tds_amount

    # create a TDS register entry
    tds_entry = TDSRegister(
        vendor_id=invoice.vendor_id,
        invoice_id=inv.id,
        tds_amount=tds_amount,
        challan_no=None,
        challan_date=None,
        deposited=False,
        form_16a_generated=False
    )
    db.session.add(tds_entry)

    db.session.commit()
    flash(f"TDS applied ({tds_rate}%) = {tds_amount:.2f}", "success")
    return redirect(url_for("view_invoice", inv_id=inv.id))


@app.route("/invoice/<int:inv_id>/record_payment", methods=["POST"])
@login_required
def record_payment(inv_id):
    if not current_user.is_accountant:
        flash("Only accountants can record payments", "danger")
        return redirect(url_for("view_invoice", inv_id=inv_id))

    inv = InvoiceExtract.query.get_or_404(inv_id)
    if inv.stage == "Paid":
        flash("Invoice already marked as Paid. No further payments allowed.", "warning")
        return redirect(url_for("view_invoice", inv_id=inv.id))

    payment_type = request.form.get("payment_type")
    amount = float(request.form.get("amount") or 0)
    utr_no = request.form.get("utr_no")
    comment = request.form.get("comment") or f"{payment_type} payment recorded"

    # Save payment row
    payment = Payment(
        vendor_invoice_id=inv.id,
        payment_type=payment_type,
        amount=amount,
        utr_no=utr_no,
        status="Cleared",
        payment_date=datetime.utcnow()
    )
    db.session.add(payment)

    # Auto-update invoice stage to Paid
    inv.stage = "Paid"
    inv.paid_comment = comment

    db.session.commit()
    flash("✅ Payment recorded and invoice marked as Paid", "success")
    return redirect(url_for("view_invoice", inv_id=inv.id))



@app.route("/invoices/queue")
@login_required
def invoice_queue():
    if not (current_user.is_accountant or current_user.role.role_name == "Budget"):
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard_invoices"))

    extracts = InvoiceExtract.query.filter_by(stage="Submitted").all()
    return render_template("invoice_queue.html", extracts=extracts)




@app.route("/invoice/<int:inv_id>/approve", methods=["POST"])
@login_required
def approve_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)

    if not (current_user.is_accountant or current_user.role.role_name == "Budget"):
        flash("Not authorized", "danger")
        return redirect(url_for("invoice_queue"))

    inv.stage = "Billing"
    inv.approved_by_id = current_user.user_id
    inv.approved_at = datetime.utcnow()
    inv.approval_comment = request.form.get("approval_comment")

    db.session.commit()
    flash("Invoice approved and moved to Billing", "success")
    return redirect(url_for("invoice_queue"))

@app.route("/invoice/<int:inv_id>/process", methods=["POST"])
@login_required
def process_invoice(inv_id):
    inv = InvoiceExtract.query.get_or_404(inv_id)

    if not (current_user.is_accountant or current_user.role.role_name == "Budget"):
        flash("Not authorized", "danger")
        return redirect(url_for("invoice_queue"))

    action = request.form.get("action")
    comment = request.form.get("approval_comment")

    if action == "approve":
        inv.stage = "Billing"
        inv.approved_by_id = current_user.user_id
        inv.approved_at = datetime.utcnow()
        inv.approval_comment = comment
        flash("Invoice approved and moved to Billing", "success")

    elif action == "reject":
        inv.stage = "Budget"
        inv.approval_comment = f"Rejected: {comment}"
        inv.approved_by_id = current_user.user_id
        inv.approved_at = datetime.utcnow()
        flash("Invoice rejected and sent back to Budget", "warning")

    db.session.commit()
    return redirect(url_for("invoice_queue"))


# Step 1: Payment Run
@app.route("/payments/run", methods=["GET", "POST"])
@login_required
def run_payments():
    invoices = InvoiceExtract.query.filter_by(stage="Billing").all()

    if request.method == "POST":
        selected_ids = request.form.getlist("invoice_ids")
        if not selected_ids:
            flash("No invoices selected!", "warning")
            return redirect(url_for("run_payments"))

        rows = []
        for inv_id in selected_ids:
            inv = InvoiceExtract.query.get(inv_id)
            tds_rate = float(request.form.get(f"tds_rate_{inv_id}", 10))
            tds_amount = inv.total_amount * (tds_rate / 100)
            net_amount = inv.total_amount - tds_amount

            # Mark Paid
            inv.stage = "Paid"
            db.session.add(inv)

            # Row for CSV
            rows.append([
                inv.order.order_number if inv.order else "N/A",
                inv.order.vendor.vendor_name if inv.order and inv.order.vendor else "N/A",
                inv.invoice_date,
                inv.invoice_number or inv.id,
                inv.total_amount,
                tds_rate,
                net_amount
            ])

        db.session.commit()

        # Generate CSV
        def generate():
            yield "SO/PO,Vendor,Invoice Date,Invoice No,Invoice Amount,TDS Rate,Net Amount\n"
            for r in rows:
                yield ",".join(map(str, r)) + "\n"

        return Response(generate(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment;filename=payments.csv"})

    return render_template("payments_run.html", invoices=invoices)



@app.route("/payments/<int:batch_id>")
@login_required
def view_payment_batch(batch_id):
    batch = PaymentBatch.query.get_or_404(batch_id)
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))
    return render_template("payment_batch_view.html", batch=batch)

# download CSV for the batch
@app.route("/payments/<int:batch_id>/download_csv")
@login_required
def download_batch_csv(batch_id):
    batch = PaymentBatch.query.get_or_404(batch_id)
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))

    # generate CSV in-memory
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(["Vendor", "BankAccount", "IFSC", "SO/PO", "Gross", "TDS", "Net", "UTR"])
    for p in batch.items:
        inv = p.vendor_invoice
        vendor = inv.order.vendor if inv and inv.order else None
        bank = vendor.bank_account_no if vendor else ""
        ifsc = vendor.ifsc_code if vendor else ""
        so_po = (inv.order.order_number if inv.order else "")
        gross = float(inv.total_amount or 0)
        tds = float(p.deductions or 0)
        net = float(p.amount or 0)
        writer.writerow([vendor.vendor_name if vendor else "", bank, ifsc, so_po, gross, tds, net, p.utr_no or ""])
    output = si.getvalue()
    mem = io.BytesIO()
    mem.write(output.encode("utf-8"))
    mem.seek(0)
    return send_file(mem, as_attachment=True, download_name=f"payment_batch_{batch.id}.csv", mimetype="text/csv")
                    

# mark a batch/payment as paid (single payment view)
@app.route("/payments/<int:batch_id>/mark_paid", methods=["GET","POST"])
@login_required
def mark_paid(batch_id):
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))
    batch = PaymentBatch.query.get_or_404(batch_id)

    if request.method == "POST":
        utr = request.form.get("utr")
        proof = request.files.get("proof")
        # optional: save proof file to disk and record filepath
        for p in batch.items:
            p.utr_no = utr
            p.payment_date = datetime.utcnow().date()
            p.status = "Cleared"
            # mark vendor invoice as Paid
            if p.vendor_invoice:
                p.vendor_invoice.stage = "Paid"
                p.vendor_invoice.paid_comment = request.form.get("paid_comment")
                p.vendor_invoice.status = "Paid"
                # Auto insert TDSRegister if deductions > 0
                if float(p.deductions or 0) > 0:
                    tds = TDSRegister(
                        vendor_id=p.vendor_invoice.vendor_id,
                        invoice_id=p.vendor_invoice.id,
                        tds_amount=p.deductions
                    )
                    db.session.add(tds)
        batch.status = "Paid"
        db.session.commit()
        flash("Batch marked as paid and invoices updated", "success")
        return redirect(url_for("view_payment_batch", batch_id=batch.id))

    return render_template("mark_paid.html", batch=batch)


# TDS Register list / edit
@app.route("/tds/register", methods=["GET","POST"])
@login_required
def tds_register_list():
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))
    # show un-deposited entries by default
    entries = TDSRegister.query.order_by(TDSRegister.challan_date.desc()).all()
    return render_template("tds_register.html", entries=entries)


@app.route("/tds/<int:tds_id>/deposit", methods=["POST"])
@login_required
def tds_deposit(tds_id):
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))
    t = TDSRegister.query.get_or_404(tds_id)
    t.challan_no = request.form.get("challan_no")
    t.challan_date = request.form.get("challan_date") or None
    t.deposited = True
    db.session.commit()
    flash("TDS marked deposited", "success")
    return redirect(url_for("tds_register_list"))

# Generate Form 16A PDF (simple CSV/placeholder) — you can replace with reportlab
@app.route("/tds/<int:vendor_id>/form16a")
@login_required
def generate_form16a(vendor_id):
    if not current_user.is_accountant:
        flash("Not authorized", "danger")
        return redirect(url_for("dashboard"))
    vendor = Vendor.query.get_or_404(vendor_id)
    # gather tds entries for vendor — you can filter by fiscal year
    entries = TDSRegister.query.filter_by(vendor_id=vendor.vendor_id, deposited=True).all()

    # For now produce a simple CSV or text file; later replace with PDF via reportlab
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(["Vendor", vendor.vendor_name])
    writer.writerow(["Invoice ID", "TDS Amount", "Challan No", "Challan Date"])
    for e in entries:
        writer.writerow([e.invoice_id, float(e.tds_amount or 0), e.challan_no or "", e.challan_date or ""])
    out = io.BytesIO()
    out.write(si.getvalue().encode("utf-8"))
    out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"form16a_vendor_{vendor.vendor_id}.csv", mimetype="text/csv")


@app.route("/support/<int:file_id>/delete", methods=["POST"])
@login_required
def delete_support_file(file_id):
    sup = InvoiceSupportFile.query.get_or_404(file_id)

    # Optional: permissions check
    if not (current_user.user_id == sup.uploaded_by or current_user.is_accountant):
        flash("You don’t have permission to delete this file.", "danger")
        return redirect(url_for("view_invoice", inv_id=sup.invoice_id))

    # Remove from disk
    if os.path.exists(sup.filepath):
        os.remove(sup.filepath)

    # Remove from DB
    db.session.delete(sup)
    db.session.commit()

    flash("Support file deleted successfully!", "success")
    return redirect(url_for("view_invoice", inv_id=sup.invoice_id))

@app.route("/payments/batches")
@login_required
def list_batches():
    batches = PaymentBatch.query.order_by(PaymentBatch.created_at.desc()).all()
    return render_template("batches.html", batches=batches)


@app.route("/client_invoice/create", methods=["GET", "POST"])
@login_required
def create_client_invoice():
    form = ClientInvoiceForm()

    # If client is selected, filter vendor invoices
    if form.client.data:
        selected_client = form.client.data
        form.vendor_invoices.query = InvoiceExtract.query.filter_by(
            client_id=selected_client.client_id,
            stage_status="Paid"
        )
    else:
        form.vendor_invoices.query = InvoiceExtract.query.filter_by(id=None)  # empty

    if form.validate_on_submit():
        selected_client = form.client.data
        client_id = selected_client.client_id

        invoice_number = form.invoice_no.data
        invoice_value = form.invoice_value.data
        invoice_date = form.invoice_date.data
        vendor_invoice_objects = form.vendor_invoices.data

        # handle file upload
        if form.invoice_copy.data:
            file = form.invoice_copy.data
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
        else:
            filename = None

        ci = ClientInvoice(
            invoice_no=invoice_number,
            client_id=client_id,
            total_amount=invoice_value,
            invoice_date=invoice_date,
            status="draft",
            created_by=current_user.user_id,
            file_path=filename,
        )
        db.session.add(ci)
        db.session.flush()

        # link vendor invoices
        for vi in vendor_invoice_objects:
            item = ClientInvoiceItem(
                client_invoice_id=ci.client_invoice_id,
                vendor_invoice_id=vi.id,
                amount=vi.total_amount
            )
            db.session.add(item)

        db.session.commit()
        flash("Client Invoice created successfully", "success")
        return redirect(url_for("dashboard_client_invoices"))

    return render_template("client_invoice/create.html", form=form)


@app.route("/client_invoice/dashboard")
@login_required
def dashboard_client_invoices():
    invoices = ClientInvoice.query.order_by(ClientInvoice.invoice_date.desc()).all()
    return render_template("client_invoice/dashboard.html", invoices=invoices)


@app.route("/client_invoice/<int:inv_id>/view")
@login_required
def view_client_invoice(inv_id):
    inv = ClientInvoice.query.get_or_404(inv_id)
    return render_template("client_invoice/view.html", inv=inv)



@app.route("/client_invoice/unlink_vendor/<int:link_id>")
@login_required
def unlink_vendor_invoice(link_id):
    link = ClientInvoiceItem.query.get_or_404(link_id)
    inv_id = link.client_invoice_id
    db.session.delete(link)
    db.session.commit()
    flash("Vendor invoice removed from client invoice", "success")
    return redirect(url_for("view_client_invoice", inv_id=inv_id))

@app.route('/uploads/<path:filename>')
@login_required
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route("/api/vendor_invoices/<int:client_id>")
@login_required
def api_vendor_invoices(client_id):
    invoices = vendor_invoice_choices(client_id)
    return jsonify([
        {
            "id": inv.id,
            "text": f"{inv.invoice_number} — ₹{(inv.total_amount or 0):,.2f} "
                    f"({inv.order.order_number if getattr(inv, 'order', None) else 'N/A'})"
        }
        for inv in invoices
    ])



# -----------------
# Run
# -----------------
if __name__ == "__main__":
    with app.app_context():
        db.create_all()  # Ensure all tables exist
    app.run(debug=True)
