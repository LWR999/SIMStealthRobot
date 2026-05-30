"""SMTP email dispatch via smtplib. Credentials loaded from environment."""
from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from simstealth.config.models import RecipientConfig

logger = logging.getLogger(__name__)


def send_email(
    subject: str,
    html_body: str,
    recipients: list[RecipientConfig],
    plain_text: str | None = None,
) -> bool:
    """Send an HTML email to all recipients.

    Returns True on success, False on failure (does not raise).
    Credentials read from: SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD.
    """
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_password = os.getenv("SMTP_PASSWORD", "")

    if not smtp_user or not smtp_password:
        logger.warning(
            "SMTP_USER or SMTP_PASSWORD not set — skipping email dispatch. "
            "Set these in .env to enable sending."
        )
        return False

    to_addresses = [r.email for r in recipients]
    if not to_addresses:
        logger.warning("No recipients configured")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = ", ".join(to_addresses)

    if plain_text:
        msg.attach(MIMEText(plain_text, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    try:
        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_password)
            server.sendmail(smtp_user, to_addresses, msg.as_string())
        logger.info("Email sent to %d recipient(s): %s", len(to_addresses), subject)
        return True
    except smtplib.SMTPException as exc:
        logger.error("Failed to send email: %s", exc)
        return False
