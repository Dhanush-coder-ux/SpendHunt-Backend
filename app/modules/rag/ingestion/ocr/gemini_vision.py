"""Gemini Vision multimodal OCR fallback + composite OCR factory."""

import asyncio
import base64
from typing import Any

from langchain_core.messages import HumanMessage

from app.config import Settings, get_settings
from app.core.ai.factory import get_llm_provider
from app.core.logging import get_logger
from app.modules.rag.ingestion.ocr.base import OCRPageResult, OCRProvider
from app.modules.rag.ingestion.ocr.preprocessor import preprocess_image_for_ocr
from app.modules.rag.ingestion.ocr.rapidocr_provider import RapidOCROCRProvider

logger = get_logger(__name__)


class GeminiVisionOCRProvider(OCRProvider):
    """Multimodal Gemini Vision OCR for difficult receipts, bills, and financial tables."""

    provider_name = "gemini_vision"

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self.model_name = self._settings.GEMINI_MODEL
        self._llm = get_llm_provider(self._settings)

    @property
    def is_available(self) -> bool:
        """True only when Gemini API key & chat model are configured."""
        return self._llm.is_configured and self._llm.as_chat_model() is not None

    async def extract_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        page_number: int = 1,
    ) -> OCRPageResult:
        chat_model = self._llm.as_chat_model()
        if chat_model is None:
            return OCRPageResult(
                page_number=page_number,
                text="",
                confidence=0.0,
                provider=self.provider_name,
                warnings=["Gemini Vision OCR requested without configured GEMINI_API_KEY."],
            )

        pre = await asyncio.to_thread(preprocess_image_for_ocr, image_bytes)
        b64 = base64.b64encode(pre.png_bytes).decode("ascii")
        prompt = (
            "Transcribe ALL visible text, dates, merchant names, line items, taxes, "
            "and monetary amounts from this financial document accurately as plain structured "
            "text. Preserve table rows cleanly. Never invent missing digits."
        )
        msg = HumanMessage(
            content=[
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]
        )
        try:
            response: Any = await asyncio.wait_for(
                chat_model.ainvoke([msg]),
                timeout=float(self._settings.AI_REQUEST_TIMEOUT_SECONDS),
            )
            content = getattr(response, "content", "")
            text = content if isinstance(content, str) else str(content)
            cleaned = text.strip()
            conf = 0.88 if cleaned else 0.0
            return OCRPageResult(
                page_number=page_number,
                text=cleaned,
                confidence=conf,
                provider=self.provider_name,
                warnings=list(pre.warnings),
            )
        except Exception as exc:
            logger.warning("gemini_vision_ocr_failed", extra={"error": type(exc).__name__})
            return OCRPageResult(
                page_number=page_number,
                text="",
                confidence=0.0,
                provider=self.provider_name,
                warnings=[*pre.warnings, "Vision OCR request failed or timed out."],
            )


class CompositeOCRProvider(OCRProvider):
    """Runs local RapidOCR first and escalates to Gemini Vision only when low-confidence."""

    provider_name = "composite_auto"
    model_name = "rapidocr+gemini_vision"

    def __init__(self, settings: Settings | None = None) -> None:
        cfg = settings or get_settings()
        self._local = RapidOCROCRProvider()
        self._vision = GeminiVisionOCRProvider(cfg)

    async def extract_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        page_number: int = 1,
    ) -> OCRPageResult:
        local_res = await self._local.extract_text_from_image(
            image_bytes=image_bytes, mime_type=mime_type, page_number=page_number
        )
        if local_res.text.strip() and local_res.confidence >= 0.60:
            return local_res

        if self._vision.is_available:
            vision_res = await self._vision.extract_text_from_image(
                image_bytes=image_bytes, mime_type=mime_type, page_number=page_number
            )
            if len(vision_res.text.strip()) > len(local_res.text.strip()):
                return vision_res
        return local_res


def get_ocr_provider(settings: Settings | None = None) -> OCRProvider:
    """Resolve configured OCR provider with graceful offline local fallback."""
    cfg = settings or get_settings()
    if cfg.OCR_PROVIDER == "rapidocr":
        return RapidOCROCRProvider()
    if cfg.OCR_PROVIDER == "gemini_vision":
        vision = GeminiVisionOCRProvider(cfg)
        return vision if vision.is_available else RapidOCROCRProvider()
    return CompositeOCRProvider(cfg)
