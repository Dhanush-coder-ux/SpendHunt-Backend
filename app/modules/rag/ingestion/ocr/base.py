"""Abstract contract for OCR and Vision document readers."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class OCRPageResult:
    """Extracted text & confidence metrics for a single page or image."""

    page_number: int
    text: str
    confidence: float
    provider: str
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class OCRResult:
    """Combined OCR output across pages or images."""

    full_text: str
    pages: list[OCRPageResult]
    average_confidence: float
    provider_name: str
    model_name: str
    warnings: list[str] = field(default_factory=list)


class OCRProvider(ABC):
    """Abstract OCR / Vision provider decoupled from engine vendor."""

    provider_name: str = "base"
    model_name: str = "none"

    @property
    def is_available(self) -> bool:
        """Whether this OCR provider is usable in the current environment."""
        return True

    @abstractmethod
    async def extract_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        page_number: int = 1,
    ) -> OCRPageResult:
        """Extract text & confidence score from raw or preprocessed image bytes."""
