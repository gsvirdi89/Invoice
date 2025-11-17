from app import create_app
from models import db, User, Vendor, Client
from werkzeug.security import generate_password_hash

app = create_app()
with app.app_context():
    db.create_all()
    if not User.query.filter_by(User_Code="admin").first():
        admin = User(User_Code="admin", User_Name="Administrator", Pwd=generate_password_hash("admin123"), Order_Create=True, Approval=True, First_Name="Admin")
        creator = User(User_Code="creator", User_Name="Creator", Pwd=generate_password_hash("creator123"), Order_Create=True, Approval=False)
        approver = User(User_Code="approver", User_Name="Approver", Pwd=generate_password_hash("approver123"), Order_Create=False, Approval=True)
        db.session.add_all([admin, creator, approver])
        db.session.commit()
    if not Vendor.query.first():
        v = Vendor(Vendor_Code="V001", Company_Name="Sample Vendor")
        db.session.add(v)
    if not Client.query.first():
        c = Client(Client_Code="C001", Client_Name="Sample Client")
        db.session.add(c)
    db.session.commit()
    print("Seed done")
