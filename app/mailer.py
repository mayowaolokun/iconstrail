import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("iconstrail.mail")


def send_email(to: str, subject: str, body: str) -> None:
    """Send a plain text email, or print it in the terminal when SMTP is not set up."""
    if not settings.smtp_host:
        print(
            f"\n----- Email (printed, not sent: SMTP_HOST is not set) -----\n"
            f"To: {to}\nSubject: {subject}\n\n{body}\n"
            f"----- End of email -----\n",
            flush=True,
        )
        return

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