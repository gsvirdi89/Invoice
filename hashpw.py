from app import app, db, User
from werkzeug.security import generate_password_hash

if __name__ == "__main__":
    with app.app_context():
        db.create_all()

        admin_user = User.query.filter_by(username="admin").first()
        if admin_user:
            if not admin_user.password_hash.startswith("pbkdf2:"):
                admin_user.password_hash = generate_password_hash("admin123")
                db.session.commit()
                print("✅ Admin password updated with hash")
            else:
                print("ℹ️ Admin password already hashed")
        else:
            print("⚠️ No admin user found")
