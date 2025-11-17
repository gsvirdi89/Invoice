from flask_wtf import FlaskForm
from wtforms import StringField, SelectField, SubmitField
from wtforms.validators import DataRequired, Optional

class VendorForm(FlaskForm):
    vendor_name = StringField("Vendor Name", validators=[DataRequired()])
    pan_no = StringField("PAN No", validators=[Optional()])
    gst_no = StringField("GST No", validators=[Optional()])
    bank_account_no = StringField("Bank Account No", validators=[Optional()])
    ifsc_code = StringField("IFSC Code", validators=[Optional()])
    tds_category = SelectField(
        "TDS Category",
        choices=[("1","1%"),("2","2%"),("10","10%"),("20","20% (No PAN)")],
        validators=[Optional()]
    )
    contact_person = StringField("Contact Person")
    email = StringField("Email")
    phone = StringField("Phone")
    address = StringField("Address")
    submit = SubmitField("Save")
