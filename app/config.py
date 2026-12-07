"""Strongly typed application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for FinPilot AI backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_NAME: str = Field(default="FinPilot AI", min_length=1)
    APP_ENV: Literal["development", "staging", "production", "test"] = Field(default="development")
    DEBUG: bool = Field(default=False)
    API_V1_PREFIX: str = Field(default="/api/v1")
    CORS_ORIGINS: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Database
    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://finpilot:finpilot@localhost:5432/finpilot_db"
    )
    DATABASE_POOL_SIZE: int = Field(default=10, ge=1, le=100)
    DATABASE_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)
    DATABASE_ECHO: bool = Field(default=False)

    # Redis & Celery
    REDIS_URL: str = Field(default="redis://localhost:6379/0")
    CELERY_BROKER_URL: str | None = Field(default=None)
    CELERY_RESULT_BACKEND: str | None = Field(default=None)

    # Security & JWT
    JWT_SECRET_KEY: SecretStr = Field(
        default=SecretStr("dev-only-insecure-secret-key-change-in-production-32chars")
    )
    JWT_ALGORITHM: str = Field(default="HS256")
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=1, le=1440)
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=30, ge=1, le=365)

    # AI (Google Gemini via LangChain/LangGraph)
    AI_PROVIDER: Literal["gemini"] = Field(default="gemini")
    GEMINI_API_KEY: SecretStr = Field(default=SecretStr(""))
    GEMINI_MODEL: str = Field(default="gemini-2.5-flash")
    AI_REQUEST_TIMEOUT_SECONDS: int = Field(default=30, ge=5, le=120)
    AI_TOOL_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)
    AI_MAX_CONCURRENCY: int = Field(default=10, ge=1, le=100)
    AI_MAX_HISTORY_MESSAGES: int = Field(default=12, ge=2, le=50)
    AI_RATE_LIMIT_PER_MINUTE: int = Field(default=30, ge=1, le=600)

    # RAG, Embeddings & Multimodal OCR
    EMBEDDING_PROVIDER: Literal["gemini", "deterministic"] = Field(default="gemini")
    GEMINI_EMBEDDING_MODEL: str = Field(default="models/text-embedding-004")
    EMBEDDING_DIMENSIONS: int = Field(default=768, ge=64, le=3072)
    OCR_PROVIDER: Literal["auto", "rapidocr", "gemini_vision"] = Field(default="auto")
    RERANK_PROVIDER: Literal["heuristic", "cross_encoder"] = Field(default="heuristic")
    DOCUMENTS_STORAGE_DIR: str = Field(default="")
    MAX_DOCUMENT_UPLOAD_BYTES: int = Field(default=20 * 1024 * 1024, ge=1024, le=104857600)
    MAX_PDF_PAGES: int = Field(default=100, ge=1, le=500)
    USER_DOCUMENT_QUOTA_BYTES: int = Field(default=200 * 1024 * 1024, ge=1048576, le=2147483648)
    RAG_TOP_K_DENSE: int = Field(default=20, ge=1, le=100)
    RAG_TOP_K_SPARSE: int = Field(default=20, ge=1, le=100)
    RAG_TOP_K_RERANK: int = Field(default=8, ge=1, le=30)
    RAG_ENABLE_HYDE: bool = Field(default=False)
    RAG_SELF_RAG_MAX_RETRIES: int = Field(default=2, ge=0, le=3)
    RAG_CACHE_TTL_SECONDS: int = Field(default=300, ge=0, le=3600)
    RAG_MIN_CONFIDENCE: float = Field(default=0.25, ge=0.0, le=1.0)

    # Object Storage (S3-compatible) & Local Report Artifacts
    STORAGE_ENDPOINT: str = Field(default="")
    STORAGE_ACCESS_KEY: SecretStr = Field(default=SecretStr(""))
    STORAGE_SECRET_KEY: SecretStr = Field(default=SecretStr(""))
    STORAGE_BUCKET: str = Field(default="finpilot-documents")
    STORAGE_REGION: str = Field(default="ap-south-1")
    REPORTS_STORAGE_DIR: str = Field(default="")

    # Email
    EMAIL_HOST: str = Field(default="")
    EMAIL_PORT: int = Field(default=587, ge=1, le=65535)
    EMAIL_USERNAME: str = Field(default="")
    EMAIL_PASSWORD: SecretStr = Field(default=SecretStr(""))
    EMAIL_FROM: str = Field(default="noreply@finpilot.local")

    # Observability
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO")
    LOG_JSON: bool = Field(default=True)
    OTEL_SERVICE_NAME: str = Field(default="finpilot-backend")
    OTEL_EXPORTER_OTLP_ENDPOINT: str = Field(default="")
    SENTRY_DSN: str = Field(default="")

    # Financial defaults
    DEFAULT_CURRENCY: str = Field(default="INR", min_length=3, max_length=3)

    @field_validator("DEFAULT_CURRENCY")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        """Ensure ISO 4217 currency code is uppercase."""
        return v.upper()

    @field_validator("API_V1_PREFIX")
    @classmethod
    def normalize_api_prefix(cls, v: str) -> str:
        """Ensure API prefix starts with / and has no trailing slash."""
        cleaned = "/" + v.strip("/")
        return cleaned

    @model_validator(mode="after")
    def validate_production_safety(self) -> "Settings":
        """Enforce safe settings in production environments."""
        secret = self.JWT_SECRET_KEY.get_secret_value()
        if len(secret) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long.")

        if self.APP_ENV == "production":
            if self.DEBUG:
                raise ValueError("DEBUG must be False when APP_ENV=production.")
            if "replace_with" in secret or "dev-only-insecure" in secret:
                raise ValueError("JWT_SECRET_KEY must be replaced with a secure production key.")
        return self

    @property
    def effective_celery_broker_url(self) -> str:
        """Return configured Celery broker URL or fall back to REDIS_URL."""
        return self.CELERY_BROKER_URL or self.REDIS_URL

    @property
    def effective_celery_result_backend(self) -> str:
        """Return configured Celery result backend or fall back to REDIS_URL."""
        return self.CELERY_RESULT_BACKEND or self.REDIS_URL


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
