from flask import Blueprint, request, render_template, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from models import db, User, Vendor, Client, OrderMst, OrderItemDtl, InvoiceDtl, PaymentDtl, DeliveryDtl
from datetime import datetime
from decimal import Decimal

orders_bp = Blueprint("orders", __name__, template_folder="templates")

def check_create_perm():
    # current_user.user is the User object via UserLogin wrapper
    return getattr(current_user, "user", None) and current_user.user.Order_Create

def check_approval_perm():
    return getattr(current_user, "user", None) and current_user.user.Approval

@orders_bp.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", user=current_user.user)

@orders_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_order():
    if not check_create_perm():
        flash("You don't have permission to create orders", "danger")
        return redirect(url_for("orders.dashboard"))

    vendors = Vendor.query.all()
    clients = Client.query.all()
    users = User.query.all()
    if request.method == "POST":
        ord_type = request.form.get("ord_type")  # "PO" or "SO"
        vendor_id = request.form.get("vendor_id")
        client_id = request.form.get("client_id")
        order_by = request.form.get("order_by")
        approved_by = request.form.get("approved_by")
        expt_date = request.form.get("expected_delivery")
        ord_date = request.form.get("order_date")
        service_desc = request.form.get("service_desc", None)

        order = OrderMst(
            Ord_Type=ord_type,
            Vendor_ID=int(vendor_id) if vendor_id else None,
            Client_ID=int(client_id) if client_id else None,
            Order_By=int(order_by) if order_by else None,
            Apprvd_By=int(approved_by) if approved_by else None,
            Expt_Delv_Date=datetime.fromisoformat(expt_date) if expt_date else None,
            Ord_Date=datetime.fromisoformat(ord_date) if ord_date else datetime.utcnow(),
            Service_Desc=service_desc,
            Approval_Status="Unapproved",
            Entered_By=current_user.user.User_ID
        )
        db.session.add(order)
        db.session.flush()  # to get Ord_ID

        total_value = Decimal("0.00")
        if ord_type == "PO":
            # Items expected to be posted as arrays
            items = request.form.getlist("item_name[]")
            rates = request.form.getlist("rate[]")
            qtys = request.form.getlist("qty[]")
            date_order_list = request.form.getlist("date_order[]")
            date_delv_list = request.form.getlist("date_delv[]")
            for i, item_name in enumerate(items):
                if not item_name.strip():
                    continue
                rate = Decimal(rates[i] or 0)
                qty = int(qtys[i] or 0)
                cal_value = rate * qty
                total_value += cal_value
                it = OrderItemDtl(
                    Ord_ID=order.Ord_ID,
                    Item=item_name,
                    Rate=rate,
                    Qty=qty,
                    Date_Order=datetime.fromisoformat(date_order_list[i]) if date_order_list[i] else None,
                    Date_Delv=datetime.fromisoformat(date_delv_list[i]) if date_delv_list[i] else None,
                    Cal_Value=cal_value
                )
                db.session.add(it)

        order.Tot_Value = total_value if total_value else None
        db.session.commit()
        flash("Order created and saved as Unapproved", "success")
        return redirect(url_for("orders.unapproved_orders"))

    return render_template("create_order.html", vendors=vendors, clients=clients, users=users)

@orders_bp.route("/unapproved")
@login_required
def unapproved_orders():
    orders = OrderMst.query.filter_by(Approval_Status="Unapproved").all()
    return render_template("orders_list.html", orders=orders, title="Unapproved Orders")

@orders_bp.route("/approved")
@login_required
def approved_orders():
    orders = OrderMst.query.filter_by(Approval_Status="Approved").all()
    return render_template("orders_list.html", orders=orders, title="Approved Orders")

@orders_bp.route("/closed")
@login_required
def closed_orders():
    orders = OrderMst.query.filter_by(Ord_Status="CLOSED").all()
    return render_template("orders_list.html", orders=orders, title="Closed Orders")

@orders_bp.route("/order/<int:ord_id>")
@login_required
def view_order(ord_id):
    order = OrderMst.query.get_or_404(ord_id)
    return render_template("order_view.html", order=order)

@orders_bp.route("/order/<int:ord_id>/approve", methods=["POST"])
@login_required
def approve_order(ord_id):
    if not check_approval_perm():
        flash("You don't have permission to approve orders", "danger")
        return redirect(url_for("orders.unapproved_orders"))
    order = OrderMst.query.get_or_404(ord_id)
    action = request.form.get("action")  # approve or reject
    remarks = request.form.get("remarks")
    if action == "approve":
        order.Approval_Status = "Approved"
        order.Apprvl_Date = datetime.utcnow()
        order.Apprvd_Rem = remarks
        order.Apprvd_By = current_user.user.User_ID
        db.session.commit()
        flash("Order approved", "success")
    else:
        order.Approval_Status = "Unapproved"
        order.Apprvd_Rem = remarks
        db.session.commit()
        flash("Order rejected and kept as Unapproved", "warning")
    return redirect(url_for("orders.unapproved_orders"))

@orders_bp.route("/order/<int:ord_id>/invoice", methods=["GET", "POST"])
@login_required
def create_invoice(ord_id):
    order = OrderMst.query.get_or_404(ord_id)
    if request.method == "POST":
        inv_no = request.form.get("inv_no")
        inv_date = request.form.get("inv_date")
        inv_detail = request.form.get("inv_detail")
        inv_amount = request.form.get("inv_amount") or order.Tot_Value or 0
        inv = InvoiceDtl(
            Ord_ID=order.Ord_ID,
            Inv_No=inv_no,
            Inv_Date=datetime.fromisoformat(inv_date) if inv_date else datetime.utcnow(),
            Inv_Dtl=inv_detail,
            Inv_Amnt=inv_amount
        )
        db.session.add(inv)
        db.session.commit()
        flash("Invoice created", "success")
        return redirect(url_for("orders.view_order", ord_id=ord_id))
    return render_template("create_invoice.html", order=order)

@orders_bp.route("/invoice/<int:inv_id>/payment", methods=["GET", "POST"])
@login_required
def create_payment(inv_id):
    inv = InvoiceDtl.query.get_or_404(inv_id)
    if request.method == "POST":
        amount = request.form.get("amount")
        deductions = request.form.get("deductions", 0)
        chq_no = request.form.get("chq_no")
        chq_date = request.form.get("chq_date")
        pay_status = request.form.get("pay_status", "Pending")
        pay = PaymentDtl(
            Ord_ID=inv.Ord_ID,
            Inv_ID=inv.Inv_ID,
            Advance=amount,
            Deductions=deductions,
            Chq_No=chq_no,
            Chq_Amnt=amount,
            Chq_Date=datetime.fromisoformat(chq_date) if chq_date else None,
            Pay_Status=pay_status
        )
        db.session.add(pay)
        db.session.commit()
        flash("Payment recorded", "success")
        return redirect(url_for("orders.view_order", ord_id=inv.Ord_ID))
    return render_template("create_payment.html", invoice=inv)

@orders_bp.route("/order/<int:ord_id>/close", methods=["POST"])
@login_required
def close_order(ord_id):
    order = OrderMst.query.get_or_404(ord_id)
    # In a real app you'd check payments and delivery confirmation
    order.Ord_Status = "CLOSED"
    order.Delv_Status = "DELIVERED"
    db.session.commit()
    flash("Order closed", "success")
    return redirect(url_for("orders.closed_orders"))
