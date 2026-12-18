from __future__ import annotations

import logging
import os
import secrets
import time
from typing import Any

from brevo import Brevo
from brevo.core.api_error import ApiError
from brevo.transactional_emails import (
    SendTransacEmailRequestSender,
    SendTransacEmailRequestToItem,
)
from dotenv import load_dotenv
from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

logger = logging.getLogger(__name__)
load_dotenv()

_VERIFICATION_SALT = "airny-email-verification-v1"
client = Brevo(api_key=os.environ.get("MAIL_API_KEY"))


def generate_otp_code() -> str:
    """Generate a cryptographically random 6-digit OTP string."""
    return f"{secrets.randbelow(1_000_000):06d}"


def generate_link_nonce() -> str:
    """Generate a unique URL-safe nonce for single-use verification links."""
    return secrets.token_urlsafe(24)


def generate_verification_token(
    *, user_id: int, email: str, nonce: str, secret_key: str | None = None
) -> str:
    key = secret_key or current_app.config["SECRET_KEY"]
    serializer = URLSafeTimedSerializer(key, salt=_VERIFICATION_SALT)
    return serializer.dumps({"uid": user_id, "email": email.lower(), "nonce": nonce})


def verify_signed_token(
    token: str, *, max_age_seconds: int, secret_key: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """Verify and decode a signed email verification link token.

    Returns (payload, error_reason).
    """
    key = secret_key or current_app.config["SECRET_KEY"]
    serializer = URLSafeTimedSerializer(key, salt=_VERIFICATION_SALT)
    try:
        payload = serializer.loads(token, max_age=max_age_seconds)
        if (
            not isinstance(payload, dict)
            or "uid" not in payload
            or "nonce" not in payload
        ):
            return None, "invalid"
        return payload, None
    except SignatureExpired:
        return None, "expired"
    except BadSignature:
        return None, "invalid"


def send_verification_email(
    *, email: str, display_name: str, otp_code: str, verify_url: str
) -> dict[str, Any]:
    """Send verification OTP & link via SMTP if configured, else log to dev outbox."""
    record = {
        "to": email,
        "display_name": display_name,
        "otp_code": otp_code,
        "verify_url": verify_url,
        "delivered_via": "outbox",
    }

    # Always keep recent outbox entry in app.extensions for testing / local dev visibility
    outbox = current_app.extensions.setdefault("mail_outbox", [])
    outbox.append(record)
    if len(outbox) > 50:
        del outbox[:-50]

    suppress = current_app.config.get("TESTING")
    if suppress:
        current_app.logger.info(
            "[DEV EMAIL VERIFICATION] To=%s OTP=%s Link=%s",
            email,
            otp_code,
            verify_url,
        )
        return record

    try:
        client.transactional_emails.send_transac_email(
            subject="Hello from Airny!",
            html_content="""
            <html>
                <body>
                    <p>Hi <b>{{params.display_name}}</b></p>
                    <p>Your 6-digit verification code is: <b>{{params.otp_code}}</b></p>
                    <p>Or verify directly with this link:<br><a href={{params.verify_url}}>{{params.verify_url}}</a></p>
            </body>
            </html>""",
            params={
                "display_name": display_name,
                "otp_code": otp_code,
                "verify_url": verify_url,
            },
            sender=SendTransacEmailRequestSender(
                name="Airny verify",
                email="verify@airnyai.com",
            ),
            to=[
                SendTransacEmailRequestToItem(
                    email=email,
                    name=display_name,
                )
            ],
        )
        record["delivered_via"] = "smtp"
    except ApiError as e:
        if e.status_code == 429:
            print(f"Rate limit exceeded. Retry after: {e.body}")

            time.sleep(60)

        elif e.status_code == 401:
            print("Invalid API key")

        elif e.status_code == 402:
            print("Insufficient credits - upgrade your plan")

        else:
            print(f"API Error {e.status_code}: {e.body}")

        logger.warning("SMTP send failed (%s); falling back to dev log outbox.", e)
        record["delivered_via"] = "outbox_fallback"


    return record