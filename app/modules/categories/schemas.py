"""Pydantic v2 schemas for transaction categories."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CategoryResponse(BaseModel):
    """Transaction category DTO."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None = None
    name: str
    category_type: Literal["income", "expense"]
    icon: str
    color: str
    is_system: bool
    created_at: datetime
    updated_at: datetime


class CategoryCreate(BaseModel):
    """Request payload for creating a custom user category."""

    name: str = Field(min_length=1, max_length=80)
    category_type: Literal["income", "expense"]
    icon: str = Field(default="tag", min_length=1, max_length=64)
    color: str = Field(default="#80775C", min_length=4, max_length=16)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        """Trim whitespace and reject blank names."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Category name cannot be blank.")
        return cleaned


class CategoryUpdate(BaseModel):
    """Partial update payload for user-owned custom categories."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    icon: str | None = Field(default=None, min_length=1, max_length=64)
    color: str | None = Field(default=None, min_length=4, max_length=16)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str | None) -> str | None:
        """Trim whitespace and reject blank names."""
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Category name cannot be blank.")
        return cleaned
