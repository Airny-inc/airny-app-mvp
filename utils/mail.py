from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

from brevo import Brevo
from brevo.core.api_error import ApiError
from brevo.transactional_emails import (
    SendTransacEmailRequestSender,
    SendTransacEmailRequestToItem,
)
from dotenv import load_dotenv
from flask import current_app

logger = logging.getLogger(__name__)
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_FOLDER = BASE_DIR.parent / "templates" / "mail_temp"

_VERIFICATION_SALT = "airny-email-verification-v1"
client = Brevo(api_key=os.environ.get("MAIL_API_KEY"))


def get_template(temp_name: str) -> str:
    with open(os.path.join(TEMPLATE_FOLDER, f"{temp_name}.html"), "r") as temp:
        template = temp.read()

    return template


class SendMail:
    def __init__(self):
        self.NAME = "Airny"
        self.FROM = os.environ.get("MAIL_DEFAULT_SENDER")


    def send_verification_email(
        self, email: str, display_name: str, otp_code: str, verify_url: str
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

        try:
            client.transactional_emails.send_transac_email(
                subject="Verify Email",
                html_content=get_template("otp"),
                params={
                    "display_name": display_name,
                    "otp_code": otp_code,
                    "verify_url": verify_url,
                },
                sender=SendTransacEmailRequestSender(
                    name="Airny verify",
                    email=self.FROM,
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

    def send_welcome_email(self, email: str, display_name: str) -> None:
        try:
            client.transactional_emails.send_transac_email(
                subject="Welcome to Airny!",
                html_content=get_template("welcome"),
                params={
                    "display_name": display_name,
                },
                sender=SendTransacEmailRequestSender(
                    name="Airny Welcome",
                    email=self.FROM,
                ),
                to=[
                    SendTransacEmailRequestToItem(
                        email=email,
                        name=display_name,
                    )
                ],
            )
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
