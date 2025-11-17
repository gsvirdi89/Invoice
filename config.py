import os

class Config:
    # General Flask settings
    SECRET_KEY = os.environ.get("SECRET_KEY", "super-secret-key")

    # Database connection (note the encoded @ -> %40)
    SQLALCHEMY_DATABASE_URI = (
        "mysql+pymysql://root:Jak%40124gsv@localhost/invoice_app"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
