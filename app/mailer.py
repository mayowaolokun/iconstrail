import json
import logging
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr

from app.config import settings

logger = logging.getLogger("iconstrail.mail")

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain text email. Never raises: a failed email is logged, and the page carries on."""
    if settings.mail_api_key:
        send_with_brevo(to, subject, body)
    elif settings.smtp_host:
        send_with_smtp(to, subject, body)
    else:
        print(
            f"\n----- Email (printed, not sent: no MAIL_API_KEY or SMTP_HOST) -----\n"
            f"To: {to}\nSubject: {subject}\n\n{body}\n"
            f"----- End of email -----\n",
            flush=True,
        )


def send_with_brevo(to: str, subject: str, body: str) -> None:
    """Brevo's email API over HTTPS. The sender address must be verified in your Brevo account."""
    name, address = parseaddr(settings.mail_from)
    payload = {
        "sender": {"name": name or "IconsTrail", "email": address},
        "to": [{"email": to}],
        "subject": subject,
        "textContent": body,
    }
    request = urllib.request.Request(
        BREVO_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"api-key": settings.mail_api_key, "content-type": "application/json", "accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if response.status >= 300:
                logger.error("Brevo refused the email to %s (status %s)", to, response.status)
    except urllib.error.HTTPError as exc:
        # Brevo explains the problem (for example an unverified sender) in the response body
        logger.error("Brevo refused the email to %s: %s %s", to, exc.code, exc.read()[:300])
    except (urllib.error.URLError, OSError):
        logger.exception("Could not reach Brevo to email %s", to)


def send_with_smtp(to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls()  # encrypt the connection before logging in
            if settings.smtp_username:
                smtp.login(settings.smtp_username, settings.smtp_password or "")
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError):
        logger.exception("Could not send email to %s", to)
