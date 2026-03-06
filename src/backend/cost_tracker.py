"""Cost tracking for Rebench runs based on token usage and model pricing."""

from __future__ import annotations

from typing import Any

# Pricing per million tokens (USD)
MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-opus-4-6":      {"input": 15.0,  "output": 75.0,  "cache_read": 1.50,  "cache_creation": 18.75},
    "claude-sonnet-4-6":    {"input": 3.0,   "output": 15.0,  "cache_read": 0.30,  "cache_creation": 3.75},
    "claude-haiku-4-5":     {"input": 0.80,  "output": 4.0,   "cache_read": 0.08,  "cache_creation": 1.00},
    "gpt-4o":               {"input": 2.50,  "output": 10.0},
    "gpt-4o-mini":          {"input": 0.15,  "output": 0.60},
    "o1":                   {"input": 15.0,  "output": 60.0},
    "o1-mini":              {"input": 1.10,  "output": 4.40},
    "o3":                   {"input": 10.0,  "output": 40.0},
    "o3-mini":              {"input": 1.10,  "output": 4.40},
    "o4-mini":              {"input": 1.10,  "output": 4.40},
    "deepseek-chat":        {"input": 0.27,  "output": 1.10,  "cache_read": 0.07},
    "deepseek-coder":       {"input": 0.14,  "output": 0.28,  "cache_read": 0.014},
    "deepseek-reasoner":    {"input": 0.55,  "output": 2.19,  "cache_read": 0.14},
    "gemini-2.5-pro":       {"input": 1.25,  "output": 10.0,  "cache_read": 0.315},
    "gemini-2.5-flash":     {"input": 0.15,  "output": 0.60,  "cache_read": 0.0375},
}

# Aliases: map common prefixed model names to canonical keys
_MODEL_ALIASES: dict[str, str] = {
    "anthropic/claude-opus-4-6": "claude-opus-4-6",
    "anthropic/claude-sonnet-4-6": "claude-sonnet-4-6",
    "anthropic/claude-haiku-4-5": "claude-haiku-4-5",
    "openai/gpt-4o": "gpt-4o",
    "openai/gpt-4o-mini": "gpt-4o-mini",
    "openai/o1": "o1",
    "openai/o1-mini": "o1-mini",
    "openai/o3": "o3",
    "openai/o3-mini": "o3-mini",
    "openai/o4-mini": "o4-mini",
}


def _resolve_model(model: str) -> str | None:
    """Resolve a model string to a canonical pricing key, or None if unknown.

    Uses longest substring match to prevent 'gpt-4o-mini' from matching 'gpt-4o'.
    """
    if not model:
        return None
    model_lower = model.lower().strip()
    # Direct exact match
    if model_lower in MODEL_PRICING:
        return model_lower
    # Alias match
    if model_lower in _MODEL_ALIASES:
        return _MODEL_ALIASES[model_lower]
    # Longest substring match (prevents 'gpt-4o-mini' from matching 'gpt-4o')
    best_key: str | None = None
    best_len = 0
    for key in MODEL_PRICING:
        if key in model_lower and len(key) > best_len:
            best_key = key
            best_len = len(key)
    return best_key


def _extract_usage(summary: dict[str, Any]) -> dict[str, int] | None:
    """Extract token usage from run summary JSON.

    Checks agent_metrics.usage first, then top-level usage.
    Returns dict with input_tokens, output_tokens, cache_read_tokens,
    cache_creation_tokens or None.
    """
    usage: dict[str, Any] | None = None

    # Try agent_metrics.usage first
    agent_metrics = summary.get("agent_metrics")
    if isinstance(agent_metrics, dict):
        am_usage = agent_metrics.get("usage")
        if isinstance(am_usage, dict) and am_usage:
            usage = am_usage

    # Fall back to top-level usage
    if usage is None:
        top_usage = summary.get("usage")
        if isinstance(top_usage, dict) and top_usage:
            usage = top_usage

    if usage is None:
        return None

    input_tokens = _safe_int(usage.get("input_tokens", 0))
    output_tokens = _safe_int(usage.get("output_tokens", 0))
    cache_read_tokens = _safe_int(usage.get("cache_read_input_tokens", 0))
    cache_creation_tokens = _safe_int(usage.get("cache_creation_input_tokens", 0))

    if input_tokens == 0 and output_tokens == 0:
        return None

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
    }


def _safe_int(val: Any) -> int:
    """Safely convert a value to int, returning 0 on failure."""
    if val is None:
        return 0
    try:
        return int(val)
    except (ValueError, TypeError):
        return 0


def calculate_cost(summary: dict[str, Any]) -> dict[str, Any] | None:
    """Calculate cost for a run based on its summary data.

    Anthropic's API includes cache_read tokens in the input_tokens total.
    We subtract cache_read_tokens and cache_creation_input_tokens from
    input_tokens before computing the base input cost, then add:
      - cache_read_cost at the discounted cache_read price
      - cache_creation_cost at 25% surcharge over input price

    Returns a cost breakdown dict or None if usage data is unavailable.
    """
    usage = _extract_usage(summary)
    if usage is None:
        return None

    model_str = str(summary.get("model", ""))
    canonical_model = _resolve_model(model_str)

    input_tokens = usage["input_tokens"]
    output_tokens = usage["output_tokens"]
    cache_read_tokens = usage["cache_read_tokens"]
    cache_creation_tokens = usage["cache_creation_tokens"]

    if canonical_model is None:
        # Unknown model -- return token counts but no cost
        return {
            "model": model_str,
            "model_known": False,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_creation_tokens": cache_creation_tokens,
            "base_input_tokens": None,
            "input_cost": None,
            "output_cost": None,
            "cache_read_cost": None,
            "cache_creation_cost": None,
            "total_cost": None,
            "cache_savings": None,
        }

    pricing = MODEL_PRICING[canonical_model]
    full_input_price = pricing["input"]
    output_price = pricing["output"]
    cache_read_price = pricing.get("cache_read", full_input_price)
    cache_creation_price = pricing.get("cache_creation", full_input_price)

    # Subtract cache tokens from input_tokens (they are included in the total)
    base_input_tokens = max(0, input_tokens - cache_read_tokens - cache_creation_tokens)

    input_cost = (max(0, base_input_tokens) / 1_000_000) * full_input_price
    output_cost = (max(0, output_tokens) / 1_000_000) * output_price
    cache_read_cost = (max(0, cache_read_tokens) / 1_000_000) * cache_read_price
    cache_creation_cost = (max(0, cache_creation_tokens) / 1_000_000) * cache_creation_price

    # Cache savings: what it would have cost at full input price minus discounted cache price
    cache_savings = (max(0, cache_read_tokens) / 1_000_000) * (full_input_price - cache_read_price)

    total_cost = input_cost + output_cost + cache_read_cost + cache_creation_cost

    return {
        "model": model_str,
        "model_known": True,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "base_input_tokens": base_input_tokens,
        "input_cost": round(input_cost, 6),
        "output_cost": round(output_cost, 6),
        "cache_read_cost": round(cache_read_cost, 6),
        "cache_creation_cost": round(cache_creation_cost, 6),
        "total_cost": round(total_cost, 4),
        "cache_savings": round(cache_savings, 4),
    }
