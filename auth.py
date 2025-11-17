from flask import Blueprint, request, render_template, redirect, url_for, flash
from models import db, User, LoginLog
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, login_user, login_required, logout_user, current_user, UserMixin
from datetime import datetime

auth_bp = Blueprint("auth", __name__, template_folder="templates")
login_manager = LoginManager()
login_manager.login_view = "auth.login"

# simple user wrapper for Flask-Login
class UserLogin(UserMixin):
    def __init__(self, user: User):
        self.user = user
        self.id = user.User_ID

    def get_id(self):
        return str(self.user.User_ID)

@login_manager.user_loader
def load_user(user_id):
    u = User.query.get(int(user_id))
    return UserLogin(u) if u else None

@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"]
        password = request.form["password"]
        user = User.query.filter((User.User_Code == username) | (User.User_Name == username)).first()
        if not user:
            flash("Invalid username or password", "danger")
            return redirect(url_for("auth.login"))
        if check_password_hash(user.Pwd, password):
            userlogin = UserLogin(user)
            login_user(userlogin)
            # log login
            log = LoginLog(User_ID=user.User_ID, User_Code=user.User_Code, Log_in_time=datetime.utcnow())
            db.session.add(log); db.session.commit()
            return redirect(url_for("orders.dashboard"))
        else:
            flash("Invalid username or password", "danger")
            return redirect(url_for("auth.login"))
    return render_template("login.html")

@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))
