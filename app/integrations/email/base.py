"""Abstract email provider contract and message models."""

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EmailMessage:
    """Immutable outbound email payload."""

    to_email: str
    subject: str
    text_body: str
    html_body: str | None = None
    template_name: str = "generic"


@dataclass(frozen=True, slots=True)
class EmailDeliveryResult:
    """Result returned by an email provider delivery attempt."""

    accepted: bool
    provider: str
    message_id: str | None = None


class EmailProvider(ABC):
    """Abstract interface for outbound transactional and security emails."""

    @abstractmethod
    async def send(self, message: EmailMessage) -> EmailDeliveryResult:
        """Deliver an email message or raise ExternalServiceError on failure."""
