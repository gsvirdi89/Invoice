from flask_wtf import FlaskForm
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from wtforms import StringField, SelectField, SubmitField, SelectMultipleField, DecimalField, DateField, FileField, SubmitField
from wtforms.validators import DataRequired, Optional
from datetime import datetime
from wtforms_sqlalchemy.fields import QuerySelectField, QuerySelectMultipleField
from sqlalchemy.orm import aliased
from sqlalchemy.sql import func

db = SQLAlchemy()

# ===============================
# Role Master
# ===============================
class Role(db.Model):
    __tablename__ = "Role_Mst"
    role_id = db.Column(db.Integer, primary_key=True)
    role_name = db.Column(db.String(50), unique=True, nullable=False)
    can_create_order = db.Column(db.Boolean, default=False)
    can_approve_order = db.Column(db.Boolean, default=False)
    can_manage_users = db.Column(db.Boolean, default=False)

    users = db.relationship("User", back_populates="role")


# ===============================
# User Master
# ===============================
class User(db.Model, UserMixin):
    __tablename__ = "User_Mst"
    user_id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(100))
    email = db.Column(db.String(100))
    role_id = db.Column(db.Integer, db.ForeignKey("Role_Mst.role_id"))
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationships
    role = db.relationship("Role", back_populates="users")
    logs = db.relationship("LoginLog", back_populates="user")


    # 🔥 Add these two
    orders_created = db.relationship(
        "Order",
        back_populates="created_by",
        foreign_keys="Order.order_by"
    )
    orders_approved = db.relationship(
        "Order",
        back_populates="approved_user",
        foreign_keys="Order.approved_by"
    )

    def get_id(self):
        return str(self.user_id)   # Flask-Login expects a string

    @property
    def is_accountant(self):
        """Returns True if this user has accountant role"""
        return (
            self.role is not None
            and self.role.role_name.strip().lower() == "accountant"
        )    
    
    @property
    def is_budget(self):
        return self.role and self.role.role_name == "Budget"
    

# ===============================
# Vendor Master
# ===============================
class Vendor(db.Model):
    __tablename__ = "Vendor_Mst"
    vendor_id = db.Column(db.Integer, primary_key=True)
    vendor_name = db.Column(db.String(255), nullable=False)
    pan_no = db.Column(db.String(50))
    gst_no = db.Column(db.String(50))
    bank_account_no = db.Column(db.String(50))
    ifsc_code = db.Column(db.String(20))
    tds_category = db.Column(db.String(10))
    contact_person = db.Column(db.String(100))
    email = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    address = db.Column(db.Text)

    orders = db.relationship("Order", back_populates="vendor")

class VendorForm(FlaskForm):
    vendor_name = StringField("Vendor Name", validators=[DataRequired()])
    pan_no = StringField("PAN No", validators=[Optional()])
    gst_no = StringField("GST No", validators=[Optional()])
    bank_account_no = StringField("Bank Account No", validators=[Optional()])
    ifsc_code = StringField("IFSC Code", validators=[Optional()])
    tds_category = SelectField(
        "TDS Category",
        choices=[
            ("1", "1%"),
            ("2", "2%"),
            ("10", "10%"),
            ("20", "20% (No PAN)")
        ],
        validators=[Optional()]
    )
    contact_person = StringField("Contact Person", validators=[Optional()])
    email = StringField("Email", validators=[Optional()])
    phone = StringField("Phone", validators=[Optional()])
    address = StringField("Address", validators=[Optional()])
    submit = SubmitField("Save")


# ===============================
# Client Master
# ===============================
class Client(db.Model):
    __tablename__ = "Client_Mst"
    __table_args__ = {'extend_existing': True}
    client_id = db.Column(db.Integer, primary_key=True)
    client_name = db.Column(db.String(100), nullable=False)
    contact_person = db.Column(db.String(100))
    email = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    address = db.Column(db.Text)

    orders = db.relationship("Order", back_populates="client")


# ===============================
# Order Master
# ===============================
class Order(db.Model):
    __tablename__ = "Order_Mst"

    # ✅ Columns (must match MySQL schema)
    order_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_number = db.Column(db.String(50), unique=True, nullable=False)
    order_type = db.Column(db.Enum("Purchase", "Service"), nullable=False)
    order_date = db.Column(db.Date, nullable=False)

    vendor_id = db.Column(db.Integer, db.ForeignKey("Vendor_Mst.vendor_id"))
    client_id = db.Column(db.Integer, db.ForeignKey("Client_Mst.client_id"))
    order_value = db.Column(db.Numeric(12, 2), default=0.00)

    order_by = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"))
    approved_by = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"))

    expected_delivery = db.Column(db.Date)
    service_description = db.Column(db.Text)

    status = db.Column(
        db.Enum("Unapproved", "Approved", "Closed"),
        default="Unapproved"
    )

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    order_category = db.Column(
        db.Enum(
            "Admin Expense",
            "Consulting Fees",
            "Courier Charges",
            "Events",
            "Travel Expense",
            "Travel Voucher",
            "Stationery",
            "Food",
            "Printing",
            name="order_category_enum"
        ),
        nullable=False
    )

    ship_to = db.Column(db.Text, nullable=False)

    # ✅ Relationships
    vendor = db.relationship("Vendor", back_populates="orders")
    client = db.relationship("Client", back_populates="orders")
    invoices = db.relationship("InvoiceExtract", back_populates="order")
    created_by = db.relationship(
        "User",
        foreign_keys=[order_by],
        back_populates="orders_created"
    )
    approved_user = db.relationship(
        "User",
        foreign_keys=[approved_by],
        back_populates="orders_approved"
    )
    items = db.relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan"
    )
    invoices = db.relationship(
        "Invoice",
        back_populates="order",
        cascade="all, delete-orphan"
    )
    deliveries = db.relationship(
        "Delivery",
        back_populates="order",
        cascade="all, delete-orphan"
    )

# ===============================
# Order Items (for Purchase Orders only)
# ===============================
class OrderItem(db.Model):
    __tablename__ = "Order_Item_Dtl"
    item_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("Order_Mst.order_id"))
    item_name = db.Column(db.String(100), nullable=False)
    unit_rate = db.Column(db.Numeric(12, 2), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    order_date = db.Column(db.Date)
    delivery_date = db.Column(db.Date)

    order = db.relationship("Order", back_populates="items")

    @property
    def total_amount(self):
        return float(self.unit_rate) * self.quantity if self.unit_rate and self.quantity else 0


# ===============================
# Invoice Details
# ===============================
class Invoice(db.Model):
    __tablename__ = "Invoice_Dtl"
    invoice_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("Order_Mst.order_id"))
    invoice_no = db.Column(db.String(50), unique=True, nullable=False)
    invoice_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.Enum("Pending", "Paid", "Partially Paid"), default="Pending")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    order = db.relationship("Order", back_populates="invoices")


# ===============================
# Payments
# ===============================
#class Payment(db.Model):
#    __tablename__ = "Payment_Dtl"
#    payment_id = db.Column(db.Integer, primary_key=True)
#    invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Dtl.invoice_id"))
#    payment_type = db.Column(db.Enum("Advance", "Full", "Partial"), nullable=False)
#    amount = db.Column(db.Numeric(12, 2), nullable=False)
#    deductions = db.Column(db.Numeric(12, 2), default=0.00)
#    cheque_no = db.Column(db.String(50))
#    utr_no = db.Column(db.String(50))
#    payment_date = db.Column(db.Date)
#    status = db.Column(db.Enum("Pending", "Cleared", "Failed"), default="Pending")
#
#   invoice = db.relationship("Invoice", back_populates="payments")


# ===============================
# Delivery Details
# ===============================
class Delivery(db.Model):
    __tablename__ = "Delivery_Dtl"
    delivery_id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("Order_Mst.order_id"))
    delivery_date = db.Column(db.Date, nullable=False)
    received_by = db.Column(db.String(100))
    remarks = db.Column(db.Text)

    order = db.relationship("Order", back_populates="deliveries")


# ===============================
# Login Log
# ===============================
class LoginLog(db.Model):
    __tablename__ = "Login_Log"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"), nullable=False)
    login_time = db.Column(db.DateTime, default=datetime.utcnow)
    ip_address = db.Column(db.String(45))

    # ✅ relationship back to User
    user = db.relationship("User", back_populates="logs")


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
    invoice_file_id = db.Column(db.Integer, db.ForeignKey("Invoice_File.id"))

    invoice_number = db.Column(db.String(100))
    invoice_date = db.Column(db.Date)
    subtotal = db.Column(db.Float)
    tax_percent = db.Column(db.Float)
    total_amount = db.Column(db.Float)

    items_text = db.Column(db.Text)
    vendor_gst = db.Column(db.String(20))

    stage = db.Column(db.String(50), default="Activity")
    assigned_to_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"))

    order_id = db.Column(db.Integer, db.ForeignKey("Order_Mst.order_id"))
    order = db.relationship("Order", backref="invoice_extracts")

    activity_comment = db.Column(db.Text)
    budget_comment = db.Column(db.Text)
    billing_comment = db.Column(db.Text)
    paid_comment = db.Column(db.Text)

    is_recurring = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    invoice_file = db.relationship("InvoiceFile")

    # ✅ Explicit foreign_keys to avoid AmbiguousForeignKeysError
    assigned_to = db.relationship("User", foreign_keys=[assigned_to_id])
    approved_by_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"))
    approved_by = db.relationship("User", foreign_keys=[approved_by_id])

    approved_at = db.Column(db.DateTime)
    approval_comment = db.Column(db.Text)

    support_files = db.relationship(
        "InvoiceSupportFile",
        backref="invoice",
        lazy=True,
        cascade="all, delete-orphan",
    )

    # Payment-related fields
    vendor_id = db.Column(db.Integer, db.ForeignKey("Vendor_Mst.vendor_id"))
    gst_amount = db.Column(db.Numeric(12, 2))
    tds_rate = db.Column(db.Numeric(5, 2))
    tds_amount = db.Column(db.Numeric(12, 2))
    net_amount_payable = db.Column(db.Numeric(12, 2))
    status = db.Column(db.String(20), default="New")  # New, Submitted, Approved, Paid

    payments = db.relationship("Payment", back_populates="vendor_invoice", cascade="all, delete-orphan", lazy=True)

    tds_entries = db.relationship("TDSRegister", back_populates="invoice",
                                  cascade="all, delete-orphan")

    stage_history = db.relationship(
    "InvoiceStageHistory",
    backref="invoice",
    order_by="InvoiceStageHistory.changed_at.desc()",
    cascade="all, delete-orphan"
    )

class InvoiceSupportFile(db.Model):
    __tablename__ = "Invoice_Support_File"

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Extract.id"), nullable=False)
    uploaded_by = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"), nullable=True)

    filename = db.Column(db.String(255), nullable=False)
    filepath = db.Column(db.Text, nullable=False)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)

    uploader = db.relationship("User")


class PaymentBatch(db.Model):
    __tablename__ = "payment_batch"
    id = db.Column(db.Integer, primary_key=True)
    created_by = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    description = db.Column(db.String(255))
    status = db.Column(db.Enum("Draft", "Scheduled", "Paid", "Cancelled"), default="Draft")

    created_by_user = db.relationship("User", foreign_keys=[created_by])

    # items: Payment entries (one per invoice)
    items = db.relationship(
        "Payment",
        backref="batch",
        lazy=True,
        cascade="all, delete-orphan"
    )


class BatchInvoice(db.Model):
    __tablename__ = "batch_invoices"

    batch_id = db.Column(db.Integer, db.ForeignKey("payment_batch.id"), primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Extract.id"), primary_key=True)
    

class Payment(db.Model):
    __tablename__ = "payment_dtl"  # you already have this table name — adjust if different
    payment_id = db.Column(db.Integer, primary_key=True)

    # link to either client invoice or vendor invoice
    client_invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Dtl.invoice_id"), nullable=True)
    vendor_invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Extract.id"), nullable=True)

    # new: link to batch
    batch_id = db.Column(db.Integer, db.ForeignKey("payment_batch.id"), nullable=True)
    

    payment_type = db.Column(db.Enum("Advance", "Full", "Partial"), nullable=False)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    deductions = db.Column(db.Numeric(12, 2), default=0.00)
    cheque_no = db.Column(db.String(50))
    utr_no = db.Column(db.String(50))
    payment_date = db.Column(db.Date)
    status = db.Column(db.Enum("Pending", "Scheduled", "Cleared", "Failed"), default="Pending")

    # relationships (explicit foreign_keys to avoid ambiguous joins)
    client_invoice = db.relationship("Invoice",
                                     backref=db.backref("payments", cascade="all, delete-orphan"),
                                     foreign_keys=[client_invoice_id])

    vendor_invoice = db.relationship("InvoiceExtract", back_populates="payments",
                                     foreign_keys=[vendor_invoice_id])

# TDSRegister (improve backrefs)
class TDSRegister(db.Model):
    __tablename__ = 'tds_register'
    tds_id = db.Column(db.Integer, primary_key=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey('Vendor_Mst.vendor_id'), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey('Invoice_Extract.id'), nullable=False)
    tds_amount = db.Column(db.Numeric(12,2))
    challan_no = db.Column(db.String(50))
    challan_date = db.Column(db.Date)
    deposited = db.Column(db.Boolean, default=False)
    form_16a_generated = db.Column(db.Boolean, default=False)

    vendor = db.relationship("Vendor", backref="tds_entries")
    invoice = db.relationship("InvoiceExtract", back_populates="tds_entries")
    
class ClientInvoice(db.Model):
    __tablename__ = 'client_invoices'
    client_invoice_id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey('Client_Mst.client_id'))
    invoice_no = db.Column(db.String(50))
    invoice_date = db.Column(db.Date)
    currency = db.Column(db.String(10))
    expense_total = db.Column(db.Numeric(12,2))
    markup_percent = db.Column(db.Numeric(5,2))
    markup_amount = db.Column(db.Numeric(12,2))
    gst_amount = db.Column(db.Numeric(12,2))
    total_amount = db.Column(db.Numeric(12,2))
    status = db.Column(db.String(20))
    created_by = db.Column(db.Integer, db.ForeignKey('User_Mst.user_id'))

    file_path = db.Column(db.String(255)) 

    items = db.relationship('ClientInvoiceItem', backref='client_invoice', cascade="all, delete-orphan")

    client = db.relationship('Client', backref='client_invoices')


class ClientInvoiceItem(db.Model):
    __tablename__ = 'client_invoice_items'
    item_id = db.Column(db.Integer, primary_key=True)
    client_invoice_id = db.Column(db.Integer, db.ForeignKey('client_invoices.client_invoice_id'))
    order_id = db.Column(db.Integer, db.ForeignKey('Order_Mst.order_id'))
    vendor_invoice_id = db.Column(db.Integer, db.ForeignKey('Invoice_Extract.id'))
    amount = db.Column(db.Numeric(12,2))

    vendor_invoice = db.relationship('InvoiceExtract', backref='client_links')  # ✅ add this



class AuditLog(db.Model):
    __tablename__ = 'audit_log'
    log_id = db.Column(db.Integer, primary_key=True)
    entity_type = db.Column(db.String(50))  # 'vendor_invoice','client_invoice', etc.
    entity_id = db.Column(db.Integer)
    user_id = db.Column(db.Integer, db.ForeignKey('User_Mst.user_id'))  # <-- correct table
    action = db.Column(db.String(50))
    timestamp = db.Column(db.DateTime, default=db.func.now())
    old_values = db.Column(db.JSON)
    new_values = db.Column(db.JSON)

class InvoiceStageHistory(db.Model):
    __tablename__ = "invoice_stage_history"
    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("Invoice_Extract.id"), nullable=False)
    stage = db.Column(db.String(50), nullable=False)
    comment = db.Column(db.Text, nullable=False)
    changed_by_id = db.Column(db.Integer, db.ForeignKey("User_Mst.user_id"), nullable=False)
    changed_by = db.relationship("User")
    changed_at = db.Column(db.DateTime, default=db.func.now())


def client_choices():
    return Client.query.all()

from sqlalchemy import func

#def vendor_invoice_choices(client_id=None):
#    if not client_id:
#        return []
#    invoices = (
#        db.session.query(InvoiceExtract)
#        .filter(func.lower(InvoiceExtract.stage) == "paid")
#        .all()
#    )
#    print("DEBUG Paid invoices for client", client_id, ":", [(i.id, i.stage) for i in invoices])
#    return invoices

def vendor_invoice_choices(client_id: int):
    if not client_id:
        return []

    # 🔹 Debug: what links exist
    rows = (
        db.session.query(
            ClientInvoiceItem.vendor_invoice_id,
            ClientInvoice.client_id
        )
        .join(ClientInvoice,
              ClientInvoice.client_invoice_id == ClientInvoiceItem.client_invoice_id)
        .filter(ClientInvoice.client_id == client_id)
        .all()
    )
    print("DEBUG linked vendor_invoice_id for client", client_id, ":", rows)

    # then your real query
    invoices = (
        db.session.query(InvoiceExtract)
        .join(ClientInvoiceItem, ClientInvoiceItem.vendor_invoice_id == InvoiceExtract.id)
        .join(ClientInvoice, ClientInvoice.client_invoice_id == ClientInvoiceItem.client_invoice_id)
        .filter(ClientInvoice.client_id == client_id)
        .filter(func.lower(InvoiceExtract.stage) == "paid")
        .all()
    )
    print("DEBUG Paid invoices for client", client_id, ":", [(inv.id, inv.stage) for inv in invoices])
    return invoices


class ClientInvoiceForm(FlaskForm):
    invoice_no = StringField("Invoice Number", validators=[DataRequired()])
    client = QuerySelectField("Client", query_factory=lambda: Client.query.all(), get_label="client_name")
    invoice_date = DateField("Invoice Date", validators=[DataRequired()])
    invoice_value = DecimalField("Invoice Value", validators=[DataRequired()])
    vendor_invoices = QuerySelectMultipleField("Vendor Invoices", get_label="invoice_number")
    invoice_copy = FileField("Invoice Copy")
    submit = SubmitField("Create")



