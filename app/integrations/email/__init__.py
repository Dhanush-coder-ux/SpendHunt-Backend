"""Email provider interfaces and delivery services."""

from app.integrations.email.base import EmailDeliveryResult, EmailMessage, EmailProvider
from app.integrations.email.providers import (
    DevelopmentEmailProvider,
    EmailService,
    SMTPEmailProvider,
    UnconfiguredEmailProvider,
    get_email_provider,
)

__all__ = [
    "DevelopmentEmailProvider",
    "EmailDeliveryResult",
    "EmailMessage",
    "EmailProvider",
    "EmailService",
    "SMTPEmailProvider",
    "UnconfiguredEmailProvider",
    "get_email_provider",
]
