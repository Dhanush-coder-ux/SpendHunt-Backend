"""Pydantic v2 response schemas for persistent notifications."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    """Serialized notification item ready for Flutter /notifications display."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    title: str
    message: str
    category: str
    event_type: str
    dedupe_key: str
    entity_type: str | None = None
    entity_id: UUID | None = None
    action_route: str | None = None
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


class NotificationMarkAllReadResponse(BaseModel):
    """Summary returned when marking all unread notifications as read."""

    marked_count: int
