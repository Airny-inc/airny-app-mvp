import os
from pathlib import Path

from dotenv import load_dotenv

# Load environment variables from .env file
base_dir = Path(__file__).resolve().parent
load_dotenv(base_dir / ".env")

# Allow HTTP redirect in development for OAuth (e.g. localhost)
if os.environ.get("FLASK_ENV") != "production":
    os.environ.setdefault("AUTHLIB_INSECURE_TRANSPORT", "true")


class Config:
    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "dev-insecure-secret-key-change-in-production"
    )

    # Database config (defaults to SQLite database in instance folder)
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{base_dir / 'instance' / 'airny.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Google OAuth settings
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    GOOGLE_DISCOVERY_URL = (
        "https://accounts.google.com/.well-known/openid-configuration"
    )

    # Email verification (OTP & signed link) settings
    OTP_EXPIRY_MINUTES = int(os.environ.get("OTP_EXPIRY_MINUTES", 15))  # noqa: PLW1508
    VERIFICATION_LINK_EXPIRY_MINUTES = int(
        os.environ.get("VERIFICATION_LINK_EXPIRY_MINUTES", 60)  # noqa: PLW1508
    )
    OTP_RESEND_COOLDOWN_SECONDS = int(
        os.environ.get("OTP_RESEND_COOLDOWN_SECONDS", 60)  # noqa: PLW1508
    )
    OTP_MAX_ATTEMPTS = int(os.environ.get("OTP_MAX_ATTEMPTS", 5))  # noqa: PLW1508

    # Optional SMTP email settings (falls back to dev outbox/logging when unset)
    MAIL_API_KEY = os.environ.get("MAIL_API_KEY")
    MAIL_DEFAULT_SENDER = os.environ.get(
        "MAIL_DEFAULT_SENDER", "no-reply@airnyai.com"
    )

    # Extension discovery directory
    # EXTENSIONS_DIR = os.environ.get(
    #     "EXTENSIONS_DIR", str(base_dir / "extensions_pkg")
    # )


class Local(Config):
    DEBUG = True


class Production(Config):
    pass