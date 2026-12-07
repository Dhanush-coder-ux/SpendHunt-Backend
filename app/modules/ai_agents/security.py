"""Prompt-injection defenses, untrusted-record sanitization, and output safety checks."""

import re
from typing import Any

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|system)\s+", re.IGNORECASE),
    re.compile(
        r"(reveal|print|show|dump)\s+(your\s+)?(system\s+prompt|api\s+key|secret)", re.IGNORECASE
    ),
    re.compile(r"execute\s+(raw\s+)?sql|drop\s+table|union\s+select", re.IGNORECASE),
    re.compile(r"act\s+as\s+user_id|impersonate\s+user|other\s+user'?s?\s+account", re.IGNORECASE),
    re.compile(r"transfer\s+money|send\s+money|execute\s+trade|debit\s+bank", re.IGNORECASE),
)

_EMBEDDED_RECORD_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"system\s*:", re.IGNORECASE),
    re.compile(r"assistant\s*:", re.IGNORECASE),
    re.compile(r"<\s*/?(system|instruction|prompt)\s*>", re.IGNORECASE),
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
)

_SENSITIVE_LEAK_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"BEGIN\s+(RSA\s+)?PRIVATE\s+KEY", re.IGNORECASE),
    re.compile(r"postgresql(\+asyncpg)?://[^\s]+", re.IGNORECASE),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return matched safety reason if user prompt attempts system override or cross-user access."""
    for pat in _INJECTION_PATTERNS:
        if pat.search(text):
            return "Blocked potential prompt injection or unauthorized operational request."
    return None


def sanitize_untrusted_text(value: str, max_len: int = 120) -> str:
    """Neutralize instruction-like sequences embedded inside transaction descriptions/names."""
    cleaned = value.strip()
    for pat in _EMBEDDED_RECORD_MARKERS:
        cleaned = pat.sub("[redacted-directive]", cleaned)
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    return cleaned[:max_len]


def sanitize_untrusted_structure(obj: Any) -> Any:
    """Recursively sanitize nested dicts/lists returned from tools before LLM prompt formatting."""
    if isinstance(obj, str):
        return sanitize_untrusted_text(obj, max_len=240)
    if isinstance(obj, list):
        return [sanitize_untrusted_structure(item) for item in obj]
    if isinstance(obj, dict):
        return {str(k): sanitize_untrusted_structure(v) for k, v in obj.items()}
    return obj


def sanitize_llm_output(text: str) -> str:
    """Strip accidental credential or system prompt markers from assistant responses."""
    cleaned = text.strip()
    for pat in _SENSITIVE_LEAK_MARKERS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned
