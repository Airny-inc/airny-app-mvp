from __future__ import annotations

import logging
import secrets
from typing import Any

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

logger = logging.getLogger(__name__)

_VERIFICATION_SALT = "airny-email-verification-v1"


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