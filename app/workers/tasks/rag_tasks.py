"""Celery background tasks for document ingestion, OCR, embeddings, and knowledge sync."""

import asyncio
from collections.abc import Coroutine
from uuid import UUID

from app.core.logging import get_logger
from app.database.session import db_manager
from app.modules.rag.ingestion_service import DocumentIngestionService
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def _run_async[T](coro: Coroutine[object, object, T]) -> T:
    return asyncio.run(coro)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="finpilot.ingest_user_document",
    bind=True,
    max_retries=3,
    default_retry_backoff=15,
    queue="document_ingestion",
)
def ingest_user_document_task(
    self: object,
    *,
    job_id: str,
    user_document_id: str,
    user_id: str,
) -> dict[str, str]:
    """Run async OCR, extraction, chunking, and pgvector indexing for a user document."""

    async def _op() -> dict[str, str]:
        async with db_manager.session_factory() as session:
            svc = DocumentIngestionService(session=session)
            job = await svc.process_user_document_pipeline(
                job_id=UUID(job_id),
                user_document_id=UUID(user_document_id),
                user_id=UUID(user_id),
            )
            return {"job_id": str(job.id), "status": job.status, "stage": job.stage}

    try:
        return _run_async(_op())
    except Exception as exc:
        logger.warning(
            "rag_ingestion_task_error",
            extra={"job_id": job_id, "error_type": type(exc).__name__},
        )
        retry_fn = getattr(self, "retry", None)
        if callable(retry_fn):
            raise retry_fn(exc=exc, countdown=15) from exc
        raise


@celery_app.task(  # type: ignore[untyped-decorator]
    name="finpilot.seed_shared_knowledge",
    queue="knowledge_sync",
)
def seed_shared_knowledge_task() -> int:
    """Idempotently populate curated India-first shared knowledge documents."""

    async def _op() -> int:
        async with db_manager.session_factory() as session:
            svc = DocumentIngestionService(session=session)
            return await svc.ensure_seed_knowledge_loaded()

    return _run_async(_op())
