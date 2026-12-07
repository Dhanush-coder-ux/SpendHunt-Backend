"""Local offline ONNX OCR provider using RapidOCR with table-row reconstruction."""

import asyncio
import statistics
import threading
from typing import Any

from app.core.logging import get_logger
from app.modules.rag.ingestion.ocr.base import OCRPageResult, OCRProvider
from app.modules.rag.ingestion.ocr.preprocessor import preprocess_image_for_ocr

logger = get_logger(__name__)

_ENGINE_LOCK = threading.Lock()
_RAPID_OCR_INSTANCE: Any = None


def _get_rapid_ocr() -> Any:
    global _RAPID_OCR_INSTANCE
    if _RAPID_OCR_INSTANCE is None:
        with _ENGINE_LOCK:
            if _RAPID_OCR_INSTANCE is None:
                from rapidocr_onnxruntime import RapidOCR

                _RAPID_OCR_INSTANCE = RapidOCR()
    return _RAPID_OCR_INSTANCE


def _run_rapid_ocr_sync(png_bytes: bytes) -> tuple[str, float]:
    engine = _get_rapid_ocr()
    result, _elapse = engine(png_bytes)
    if not result:
        return "", 0.0

    tokens: list[tuple[float, float, float, float, str, float]] = []
    heights: list[float] = []
    for item in result:
        if len(item) < 3:
            continue
        box, text, score = item[0], str(item[1]).strip(), float(item[2])
        if not text:
            continue
        ys = [float(pt[1]) for pt in box]
        xs = [float(pt[0]) for pt in box]
        y_mid = sum(ys) / len(ys)
        x_left = min(xs)
        x_right = max(xs)
        h = max(1.0, max(ys) - min(ys))
        heights.append(h)
        tokens.append((y_mid, x_left, x_right, h, text, score))

    if not tokens:
        return "", 0.0

    median_h = statistics.median(heights) if heights else 20.0
    row_tol = max(10.0, median_h * 0.55)

    # Cluster tokens horizontally aligned on the same visual row, then sort left-to-right.
    tokens.sort(key=lambda t: (t[0], t[1]))
    rows: list[list[tuple[float, float, float, float, str, float]]] = []
    for tok in tokens:
        if not rows:
            rows.append([tok])
            continue
        current_row = rows[-1]
        cluster_y = sum(t[0] for t in current_row) / len(current_row)
        if abs(tok[0] - cluster_y) <= row_tol:
            current_row.append(tok)
        else:
            rows.append([tok])

    reconstructed_lines: list[str] = []
    all_scores: list[float] = []
    for row in rows:
        row.sort(key=lambda t: t[1])
        parts: list[str] = []
        prev_x_right: float | None = None
        for _ym, x_left, x_right, h, text, score in row:
            if prev_x_right is not None:
                gap = x_left - prev_x_right
                parts.append("  " if gap > max(12.0, h * 0.45) else " ")
            parts.append(text)
            prev_x_right = x_right
            all_scores.append(score)
        line_str = "".join(parts).strip()
        if line_str:
            reconstructed_lines.append(line_str)

    joined = "\n".join(reconstructed_lines)
    avg_conf = sum(all_scores) / len(all_scores) if all_scores else 0.0
    return joined, min(max(avg_conf, 0.0), 1.0)


class RapidOCROCRProvider(OCRProvider):
    """Fast local CPU neural OCR provider (zero external API calls)."""

    provider_name = "rapidocr"
    model_name = "rapidocr-onnxruntime-ppocr"

    async def extract_text_from_image(
        self,
        *,
        image_bytes: bytes,
        mime_type: str,
        page_number: int = 1,
    ) -> OCRPageResult:
        _ = mime_type
        pre = await asyncio.to_thread(preprocess_image_for_ocr, image_bytes)
        warnings = list(pre.warnings)
        try:
            text, conf = await asyncio.to_thread(_run_rapid_ocr_sync, pre.png_bytes)
        except Exception as exc:
            logger.warning("rapidocr_execution_failed", extra={"error": type(exc).__name__})
            warnings.append("Local OCR encountered an error decoding image text.")
            return OCRPageResult(
                page_number=page_number,
                text="",
                confidence=0.0,
                provider=self.provider_name,
                warnings=warnings,
            )

        if not text.strip():
            warnings.append("No legible text detected by local OCR.")
        elif conf < 0.55:
            warnings.append("Low OCR confidence; please review extracted amounts carefully.")

        return OCRPageResult(
            page_number=page_number,
            text=text,
            confidence=round(conf, 4),
            provider=self.provider_name,
            warnings=warnings,
        )
