"""Semantic, heading-aware, table-preserving hierarchical Parent-Child chunker."""

import re
from dataclasses import dataclass, field
from typing import Any

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """Intermediate chunk specification before DB persistence and embedding."""

    chunk_index: int
    chunk_level: str  # "parent" | "child"
    parent_index: int | None
    section_title: str | None
    page_number: int | None
    content: str
    token_count: int
    char_start: int
    char_end: int
    metadata_json: dict[str, Any] = field(default_factory=dict)


def estimate_tokens(text: str) -> int:
    """Approximate token count safely without requiring external tokenizer binaries."""
    words = len(text.split())
    return max(1, int(words * 1.3)) if text.strip() else 0


def _split_sections_and_blocks(text: str) -> list[tuple[str | None, str]]:
    """Split text into logical (section_title, block_text) keeping tables cohesive."""
    lines = text.splitlines()
    blocks: list[tuple[str | None, str]] = []
    current_section: str | None = None
    buf: list[str] = []

    def _flush() -> None:
        joined = "\n".join(buf).strip()
        if joined:
            blocks.append((current_section, joined))
        buf.clear()

    for line in lines:
        m = _HEADING_RE.match(line.strip())
        if m:
            _flush()
            current_section = m.group(2).strip()[:200]
            buf.append(line.strip())
            continue
        if not line.strip():
            # Keep markdown tables unbroken on internal newlines, split regular paragraphs
            if buf and not buf[-1].lstrip().startswith("|"):
                _flush()
            continue
        buf.append(line)
    _flush()
    return blocks


def _slice_with_overlap(text: str, max_chars: int, overlap: int) -> list[str]:
    """Slice large block into overlapping sub-chunks respecting table headers & sentence bounds."""
    stripped = text.strip()
    if not stripped:
        return []
    if len(stripped) <= max_chars:
        return [stripped]

    # Preserve markdown table header if splitting a long CSV/table block
    lines = stripped.splitlines()
    if len(lines) >= 3 and lines[0].lstrip().startswith("|") and "---" in lines[1]:
        header = f"{lines[0]}\n{lines[1]}"
        chunks: list[str] = []
        current: list[str] = [header]
        cur_len = len(header)
        for row in lines[2:]:
            if cur_len + len(row) + 1 > max_chars and len(current) > 2:
                chunks.append("\n".join(current))
                current = [header, row]
                cur_len = len(header) + len(row) + 1
            else:
                current.append(row)
                cur_len += len(row) + 1
        if len(current) > 2:
            chunks.append("\n".join(current))
        return chunks

    slices: list[str] = []
    start = 0
    step_back = min(overlap, max_chars // 3)
    while start < len(stripped):
        end = min(len(stripped), start + max_chars)
        if end < len(stripped):
            # Prefer clean break at period or whitespace near end
            break_pos = max(
                stripped.rfind(". ", start + max_chars // 2, end),
                stripped.rfind("\n", start + max_chars // 2, end),
                stripped.rfind(" ", start + max_chars // 2, end),
            )
            if break_pos > start + 40:
                end = break_pos + 1
        part = stripped[start:end].strip()
        if part:
            slices.append(part)
        if end >= len(stripped):
            break
        start = max(start + 1, end - step_back)
    return slices


def chunk_document_hierarchical(
    *,
    text: str,
    page_number: int | None = None,
    parent_max_chars: int = 1400,
    child_max_chars: int = 420,
    child_overlap_chars: int = 80,
) -> tuple[list[ChunkDraft], list[ChunkDraft]]:
    """Build two-level parent-child chunk hierarchy with clean section and table boundaries."""
    cleaned = text.strip()
    if not cleaned:
        return [], []

    blocks = _split_sections_and_blocks(cleaned)
    parent_texts: list[tuple[str | None, str]] = []

    cur_sec: str | None = None
    cur_parts: list[str] = []
    cur_len = 0

    for sec, blk in blocks:
        if cur_parts and (
            cur_len + len(blk) + 2 > parent_max_chars or (sec != cur_sec and cur_len > 500)
        ):
            parent_texts.append((cur_sec, "\n\n".join(cur_parts)))
            cur_parts = []
            cur_len = 0
        if not cur_parts:
            cur_sec = sec
        cur_parts.append(blk)
        cur_len += len(blk) + 2

    if cur_parts:
        parent_texts.append((cur_sec, "\n\n".join(cur_parts)))

    parents: list[ChunkDraft] = []
    children: list[ChunkDraft] = []
    char_cursor = 0
    child_counter = 0

    for p_idx, (sec, p_text) in enumerate(parent_texts):
        c_start = char_cursor
        c_end = c_start + len(p_text)
        char_cursor = c_end + 2
        parents.append(
            ChunkDraft(
                chunk_index=p_idx,
                chunk_level="parent",
                parent_index=None,
                section_title=sec,
                page_number=page_number,
                content=p_text,
                token_count=estimate_tokens(p_text),
                char_start=c_start,
                char_end=c_end,
                metadata_json={"level": "parent"},
            )
        )

        child_pieces = _slice_with_overlap(p_text, child_max_chars, child_overlap_chars)
        local_offset = c_start
        for c_piece in child_pieces:
            children.append(
                ChunkDraft(
                    chunk_index=child_counter,
                    chunk_level="child",
                    parent_index=p_idx,
                    section_title=sec,
                    page_number=page_number,
                    content=c_piece,
                    token_count=estimate_tokens(c_piece),
                    char_start=local_offset,
                    char_end=local_offset + len(c_piece),
                    metadata_json={"level": "child", "parent_index": p_idx},
                )
            )
            local_offset += max(1, len(c_piece) - child_overlap_chars)
            child_counter += 1

    return parents, children
