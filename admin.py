from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required
from models import db, User
from werkzeug.security import generate_password_hash

admin_bp = Blueprint("admin", __name__, template_folder="templates")

@admin_bp.route("/users")
@login_required
def list_users():
    users = User.query.all()
    return render_template("users_list.html", users=users)

@admin_bp.route("/users/create", methods=["GET", "POST"])
@login_required
def create_user():
    if request.method == "POST":
        code = request.form.get("user_code")
        name = request.form.get("user_name")
        pwd = request.form.get("password")
        order_create = bool(request.form.get("order_create"))
        approval = bool(request.form.get("approval"))
        limit = request.form.get("limit") or 0
        u = User(
            User_Code=code,
            User_Name=name,
            Pwd=generate_password_hash(pwd),
            Order_Create=order_create,
            Approval=approval,
            Limit=limit
        )
        db.session.add(u)
        db.session.commit()
        flash("User created", "success")
        return redirect(url_for("admin.list_users"))
    return render_template("create_user.html")
