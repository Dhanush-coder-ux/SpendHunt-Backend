"""Celery application configuration for FinPilot AI background tasks."""

from celery import Celery

from app.config import get_settings
from app.workers.schedules import CELERY_BEAT_SCHEDULE

settings = get_settings()

celery_app = Celery(
    "finpilot_workers",
    broker=settings.effective_celery_broker_url,
    backend=settings.effective_celery_result_backend,
    include=[
        "app.workers.tasks.financial_monitoring",
        "app.workers.tasks.ai_tasks",
        "app.workers.tasks.rag_tasks",
        "app.workers.tasks.recommendation_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_routes={
        "finpilot.ingest_user_document": {"queue": "document_ingestion"},
        "finpilot.seed_shared_knowledge": {"queue": "knowledge_sync"},
    },
    beat_schedule=CELERY_BEAT_SCHEDULE,
)
