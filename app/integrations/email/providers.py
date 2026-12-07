"""Email provider implementations (Development, SMTP, Unconfigured) and email service."""

import asyncio
import smtplib
import uuid
from email.message import EmailMessage as StdEmailMessage

from app.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.integrations.email.base import EmailDeliveryResult, EmailMessage, EmailProvider

logger = get_logger(__name__)


class DevelopmentEmailProvider(EmailProvider):
    """In-memory/dev email backend that never leaks sensitive tokens into logs."""

    def __init__(self) -> None:
        self.outbox: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> EmailDeliveryResult:
        """Record email message in dev outbox and log non-sensitive delivery metadata."""
        self.outbox.append(message)
        domain = message.to_email.split("@")[-1] if "@" in message.to_email else "unknown"
        msg_id = f"dev-{uuid.uuid4()}"
        logger.info(
            "Development email recorded",
            extra={
                "provider": "development",
                "template": message.template_name,
                "recipient_domain": domain,
                "message_id": msg_id,
            },
        )
        return EmailDeliveryResult(accepted=True, provider="development", message_id=msg_id)


class SMTPEmailProvider(EmailProvider):
    """Production SMTP email provider using STARTTLS."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        from_email: str,
    ) -> None:
        if not host:
            raise ExternalServiceError("SMTP host is not configured.")
        self._host = host
        self._port = port
        self._username = username
        self._password = password
        self._from_email = from_email

    def _send_sync(self, message: EmailMessage) -> str:
        mime = StdEmailMessage()
        mime["Subject"] = message.subject
        mime["From"] = self._from_email
        mime["To"] = message.to_email
        mime.set_content(message.text_body)
        if message.html_body:
            mime.add_alternative(message.html_body, subtype="html")

        with smtplib.SMTP(self._host, self._port, timeout=10) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            if self._username and self._password:
                server.login(self._username, self._password)
            server.send_message(mime)
        return f"smtp-{uuid.uuid4()}"

    async def send(self, message: EmailMessage) -> EmailDeliveryResult:
        """Send email via SMTP offloaded to a worker thread."""
        try:
            msg_id = await asyncio.to_thread(self._send_sync, message)
        except Exception as exc:
            logger.error(
                "SMTP email delivery failed",
                extra={"template": message.template_name, "error": str(exc)},
            )
            raise ExternalServiceError("Unable to deliver email notification.") from exc

        return EmailDeliveryResult(accepted=True, provider="smtp", message_id=msg_id)


class UnconfiguredEmailProvider(EmailProvider):
    """Explicit fail-closed provider when production/staging email is unconfigured."""

    async def send(self, message: EmailMessage) -> EmailDeliveryResult:
        """Refuse to pretend an email was delivered when no provider is configured."""
        logger.error(
            "Email delivery attempted without configured provider",
            extra={"template": message.template_name},
        )
        raise ExternalServiceError(
            "Email delivery provider is not configured.",
            error_code="email_provider_unconfigured",
        )


def get_email_provider(settings: Settings | None = None) -> EmailProvider:
    """Resolve active email provider based on environment and SMTP settings."""
    cfg = settings or get_settings()
    if cfg.EMAIL_HOST and cfg.EMAIL_HOST != "smtp.example.com":
        return SMTPEmailProvider(
            host=cfg.EMAIL_HOST,
            port=cfg.EMAIL_PORT,
            username=cfg.EMAIL_USERNAME,
            password=cfg.EMAIL_PASSWORD.get_secret_value(),
            from_email=cfg.EMAIL_FROM,
        )
    if cfg.APP_ENV in ("development", "test"):
        return DevelopmentEmailProvider()
    return UnconfiguredEmailProvider()


class EmailService:
    """High-level transactional and security email builder."""

    def __init__(self, provider: EmailProvider) -> None:
        self._provider = provider

    async def send_verification_email(
        self,
        *,
        to_email: str,
        full_name: str,
        verification_token: str,
    ) -> EmailDeliveryResult:
        """Send email verification token to newly registered or unverified users."""
        msg = EmailMessage(
            to_email=to_email,
            subject="Verify your FinPilot AI email address",
            template_name="email_verification",
            text_body=(
                f"Hello {full_name},\n\n"
                "Please verify your FinPilot AI account using the verification token below:\n\n"
                f"{verification_token}\n\n"
                "This token expires in 24 hours. "
                "If you did not create an account, ignore this email."
            ),
        )
        return await self._provider.send(msg)

    async def send_password_reset_email(
        self,
        *,
        to_email: str,
        full_name: str,
        reset_token: str,
    ) -> EmailDeliveryResult:
        """Send password reset instructions and single-use token."""
        msg = EmailMessage(
            to_email=to_email,
            subject="Reset your FinPilot AI password",
            template_name="password_reset",
            text_body=(
                f"Hello {full_name},\n\n"
                "Use the single-use token below to reset your FinPilot AI password:\n\n"
                f"{reset_token}\n\n"
                "This token expires in 30 minutes. "
                "If you did not request a reset, secure your account."
            ),
        )
        return await self._provider.send(msg)

    async def send_security_notification(
        self,
        *,
        to_email: str,
        full_name: str,
        event_title: str,
        event_detail: str,
    ) -> EmailDeliveryResult:
        """Notify user of security-sensitive events (password change, token reuse)."""
        msg = EmailMessage(
            to_email=to_email,
            subject=f"FinPilot AI Security Alert: {event_title}",
            template_name="security_alert",
            text_body=(
                f"Hello {full_name},\n\n"
                f"Security event detected on your FinPilot AI account: {event_title}\n"
                f"{event_detail}\n\n"
                "If this was not you, please reset your password immediately."
            ),
        )
        return await self._provider.send(msg)
