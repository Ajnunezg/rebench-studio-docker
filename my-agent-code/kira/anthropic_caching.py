"""Anthropic prompt caching utilities for KIRA agent.

Implements cache-aware message construction to reduce token costs and latency
when using Anthropic models with the beta prompt caching feature.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

logger = logging.getLogger(__name__)

# Tracks cumulative cache statistics across the session
_session_stats: dict[str, int] = {
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
    "total_input_tokens": 0,
    "total_output_tokens": 0,
    "api_calls": 0,
}


def get_session_stats() -> dict[str, int]:
    """Return a copy of cumulative cache statistics."""
    return dict(_session_stats)


def reset_session_stats() -> None:
    """Reset cumulative cache statistics."""
    for key in _session_stats:
        _session_stats[key] = 0


def update_session_stats(usage: dict[str, Any]) -> None:
    """Accumulate usage stats from an API response."""
    _session_stats["api_calls"] += 1
    _session_stats["cache_creation_input_tokens"] += int(
        usage.get("cache_creation_input_tokens", 0)
    )
    _session_stats["cache_read_input_tokens"] += int(
        usage.get("cache_read_input_tokens", 0)
    )
    _session_stats["total_input_tokens"] += int(usage.get("input_tokens", 0))
    _session_stats["total_output_tokens"] += int(usage.get("output_tokens", 0))


def build_cached_system_message(system_text: str) -> list[dict[str, Any]]:
    """Build a system message with cache_control for Anthropic prompt caching.

    The system prompt is wrapped with cache_control: {"type": "ephemeral"}
    so that repeated calls with the same system prompt benefit from caching.
    """
    return [
        {
            "type": "text",
            "text": system_text,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def content_hash(text: str) -> str:
    """Return a short SHA-256 hex digest for deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def build_cached_user_message(content: str | list[dict[str, Any]]) -> dict[str, Any]:
    """Build a user message, optionally marking the last block for caching."""
    if isinstance(content, str):
        blocks: list[dict[str, Any]] = [{"type": "text", "text": content}]
    else:
        blocks = list(content)

    if blocks:
        blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}

    return {"role": "user", "content": blocks}
