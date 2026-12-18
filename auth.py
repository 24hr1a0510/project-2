import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).with_name(".env"))


class PasswordResetDeliveryError(Exception):
    """A safe message delivery error for password recovery."""


@dataclass(frozen=True)
class PasswordResetMailSettings:
    host: str
    port: int
    username: str
    password: str
    sender: str
    reset_secret: str


def get_password_reset_mail_settings() -> PasswordResetMailSettings:
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    reset_secret = os.getenv("QUIZFORGE_RESET_SECRET", "")
    sender = os.getenv("SMTP_FROM", username).strip()
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    try:
        port = int(os.getenv("SMTP_PORT", "465"))
    except ValueError as error:
        raise PasswordResetDeliveryError(
            "Password recovery is not configured."
        ) from error

    if (
        not username
        or not password
        or not sender
        or not host
        or not 1 <= port <= 65535
        or len(reset_secret.encode("utf-8")) < 32
    ):
        raise PasswordResetDeliveryError(
            "Password recovery is not configured."
        )

    return PasswordResetMailSettings(
        host=host,
        port=port,
        username=username,
        password=password,
        sender=sender,
        reset_secret=reset_secret,
    )


def send_password_reset_code(
    recipient: str,
    code: str,
    settings: PasswordResetMailSettings,
) -> None:
    message = EmailMessage()
    message["Subject"] = "QuizForge password reset verification"
    message["From"] = settings.sender
    message["To"] = recipient
    message.set_content(
        "Use this verification code to reset your QuizForge password: "
        f"{code}\n\n"
        "This code expires in 10 minutes and can be used only once. "
        "If you did not request a password reset, you can ignore this message."
    )

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(
            settings.host,
            settings.port,
            timeout=15,
            context=context,
        ) as server:
            server.login(settings.username, settings.password)
            refused = server.send_message(message)
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
    except (OSError, smtplib.SMTPException) as error:
        raise PasswordResetDeliveryError(
            "Could not send the verification email. Please try again later."
        ) from error
