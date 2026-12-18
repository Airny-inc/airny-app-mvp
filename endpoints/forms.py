from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length, Regexp


class LoginForm(FlaskForm):
    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Email is required."),
            Email(message="Please enter a valid email address."),
        ],
        render_kw={"placeholder": "you@example.com", "autocomplete": "email"},
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Password is required.")],
        render_kw={"placeholder": "••••••••", "autocomplete": "current-password"},
    )
    remember_me = BooleanField("Remember me")
    submit = SubmitField("Sign In")


class RegisterForm(FlaskForm):
    name = StringField(
        "Full Name",
        validators=[Length(max=100)],
        render_kw={"placeholder": "John Doe", "autocomplete": "name"},
    )
    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Email is required."),
            Email(message="Please enter a valid email address."),
            Length(max=255),
        ],
        render_kw={"placeholder": "you@example.com", "autocomplete": "email"},
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Password is required."),
            Length(min=6, message="Password must be at least 6 characters long."),
        ],
        render_kw={"placeholder": "••••••••", "autocomplete": "new-password"},
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
        render_kw={"placeholder": "••••••••", "autocomplete": "new-password"},
    )
    submit = SubmitField("Create Account")


class OTPVerifyForm(FlaskForm):
    otp_code = StringField(
        "6-Digit Verification Code",
        validators=[
            DataRequired(message="Verification code is required."),
            Regexp(r"^\d{6}$", message="Please enter the 6-digit numeric code."),
        ],
        render_kw={
            "placeholder": "123456",
            "maxlength": "6",
            "inputmode": "numeric",
            "autocomplete": "one-time-code",
        },
    )
    submit = SubmitField("Verify Email")


class OnboardingForm(FlaskForm):
    business_name = StringField(
        "Business / Workspace Name",
        validators=[
            DataRequired(message="Business name is required."),
            Length(min=2, max=160),
        ],
        render_kw={"placeholder": "Acme Coffee Co."},
    )
    currency = SelectField(
        "Currency",
        choices=[
            ("USD", "USD ($)"),
            ("EUR", "EUR (€)"),
            ("GBP", "GBP (£)"),
            ("NGN", "NGN (₦)"),
            ("CAD", "CAD ($)"),
            ("AUD", "AUD ($)"),
        ],
        default="USD",
    )
    country = SelectField(
        "Country",
        choices=[
            ("US", "United States"),
            ("GB", "United Kingdom"),
            ("DE", "Germany"),
            ("NG", "Nigeria"),
            ("CA", "Canada"),
            ("AU", "Australia"),
        ],
        default="US",
    )
    timezone = SelectField(
        "Timezone",
        choices=[
            ("UTC", "UTC"),
            ("America/New_York", "America/New_York"),
            ("America/Los_Angeles", "America/Los_Angeles"),
            ("Europe/London", "Europe/London"),
            ("Europe/Berlin", "Europe/Berlin"),
            ("Africa/Lagos", "Africa/Lagos"),
        ],
        default="UTC",
    )
    category = SelectField(
        "Business Category",
        choices=[
            ("retail", "Retail & Storefront"),
            ("ecommerce", "E-Commerce"),
            ("food_beverage", "Food & Beverage"),
            ("services", "Professional Services"),
            ("logistics", "Logistics & Supply"),
        ],
        default="retail",
    )
    submit = SubmitField("Complete Setup")
