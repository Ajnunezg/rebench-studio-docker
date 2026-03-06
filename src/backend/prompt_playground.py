"""Prompt Playground backend — run a prompt against multiple models side-by-side."""

from __future__ import annotations

import datetime
import http.client
import json
import os
import pathlib
import re
import ssl
import threading
import time
import uuid
from typing import Any

RESULTS_ROOT = pathlib.Path(os.environ.get("RESULTS_ROOT", "/tmp/results"))
PLAYGROUND_DIR = RESULTS_ROOT / ".playground"

_SAFE_SESSION_RE = re.compile(r"^[a-zA-Z0-9_\-]{1,64}$")


def _validate_session_id(session_id: str) -> str:
    """Validate a session ID to prevent path traversal."""
    if not session_id or not _SAFE_SESSION_RE.match(session_id):
        raise ValueError(f"Invalid session_id: {session_id!r}")
    return session_id

# Pricing per million tokens (USD) — subset used for cost estimation.
MODEL_PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
    "claude-opus-4-20250514":   {"input": 15.0, "output": 75.0},
    "gpt-4o":                   {"input": 5.0, "output": 15.0},
    "gpt-4o-mini":              {"input": 0.15, "output": 0.6},
    "o3-mini":                  {"input": 1.10, "output": 4.40},
    "gemini-2.0-flash":         {"input": 0.10, "output": 0.40},
    "deepseek-chat":            {"input": 0.14, "output": 0.28},
}


def _resolve_pricing(model: str) -> dict[str, float] | None:
    """Find the best pricing entry for a model name (longest substring match)."""
    model_lower = model.lower().strip()
    if model_lower in MODEL_PRICING:
        return MODEL_PRICING[model_lower]
    best_key: str | None = None
    best_len = 0
    for key in MODEL_PRICING:
        if key in model_lower and len(key) > best_len:
            best_key = key
            best_len = len(key)
    if best_key is not None:
        return MODEL_PRICING[best_key]
    return None


def _estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    """Estimate USD cost for the given token counts."""
    pricing = _resolve_pricing(model)
    if pricing is None:
        return 0.0
    cost = (tokens_in / 1_000_000) * pricing["input"] + (tokens_out / 1_000_000) * pricing["output"]
    return round(cost, 6)


# ---------------------------------------------------------------------------
# Model calling helpers
# ---------------------------------------------------------------------------

def _call_anthropic(model: str, prompt: str, temperature: float, max_tokens: int) -> dict[str, Any]:
    """Call the Anthropic Messages API via http.client."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return {
            "response": "(ANTHROPIC_API_KEY not set)",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": 0.0,
            "ttft_ms": 0.0,
        }

    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    })

    ctx = ssl.create_default_context()
    t0 = time.time()
    ttft = 0.0
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=120, context=ctx)
    try:
        conn.request(
            "POST",
            "/v1/messages",
            body=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
        )
        resp = conn.getresponse()
        ttft = (time.time() - t0) * 1000
        raw = resp.read().decode("utf-8")
        latency_ms = (time.time() - t0) * 1000
    except Exception as exc:
        latency_ms = (time.time() - t0) * 1000
        return {
            "response": f"(Anthropic API error: {exc})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }
    finally:
        conn.close()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {
            "response": f"(Invalid JSON from Anthropic: {raw[:200]})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }

    if resp.status != 200:
        err_msg = data.get("error", {}).get("message", raw[:200])
        return {
            "response": f"(Anthropic HTTP {resp.status}: {err_msg})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }

    # Extract text from content blocks
    content_blocks = data.get("content", [])
    text_parts = [b.get("text", "") for b in content_blocks if b.get("type") == "text"]
    response_text = "".join(text_parts)

    usage = data.get("usage", {})
    tokens_in = usage.get("input_tokens", 0)
    tokens_out = usage.get("output_tokens", 0)

    return {
        "response": response_text,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_ms": round(latency_ms, 1),
        "ttft_ms": round(ttft, 1),
    }


def _call_openai(model: str, prompt: str, temperature: float, max_tokens: int) -> dict[str, Any]:
    """Call the OpenAI Chat Completions API via http.client."""
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        return {
            "response": "(OPENAI_API_KEY not set)",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": 0.0,
            "ttft_ms": 0.0,
        }

    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [{"role": "user", "content": prompt}],
    })

    ctx = ssl.create_default_context()
    t0 = time.time()
    ttft = 0.0
    conn = http.client.HTTPSConnection("api.openai.com", timeout=120, context=ctx)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
        )
        resp = conn.getresponse()
        ttft = (time.time() - t0) * 1000
        raw = resp.read().decode("utf-8")
        latency_ms = (time.time() - t0) * 1000
    except Exception as exc:
        latency_ms = (time.time() - t0) * 1000
        return {
            "response": f"(OpenAI API error: {exc})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }
    finally:
        conn.close()

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {
            "response": f"(Invalid JSON from OpenAI: {raw[:200]})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }

    if resp.status != 200:
        err_msg = data.get("error", {}).get("message", raw[:200])
        return {
            "response": f"(OpenAI HTTP {resp.status}: {err_msg})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": round(latency_ms, 1),
            "ttft_ms": round(ttft, 1),
        }

    choices = data.get("choices", [])
    response_text = choices[0]["message"]["content"] if choices else ""

    usage = data.get("usage", {})
    tokens_in = usage.get("prompt_tokens", 0)
    tokens_out = usage.get("completion_tokens", 0)

    return {
        "response": response_text,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_ms": round(latency_ms, 1),
        "ttft_ms": round(ttft, 1),
    }


def _call_model(model: str, prompt: str, temperature: float, max_tokens: int) -> dict[str, Any]:
    """Route a model call to the appropriate provider.

    Returns dict with keys: response, tokens_in, tokens_out, latency_ms, ttft_ms.
    """
    model_lower = model.lower()
    try:
        if model_lower.startswith("claude"):
            return _call_anthropic(model, prompt, temperature, max_tokens)
        if model_lower.startswith(("gpt-", "o1", "o3", "o4")):
            return _call_openai(model, prompt, temperature, max_tokens)
        # Unsupported provider — return a stub
        return {
            "response": f"(API not configured for model)",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": 0.0,
            "ttft_ms": 0.0,
        }
    except Exception as exc:
        return {
            "response": f"(Unexpected error: {exc})",
            "tokens_in": 0,
            "tokens_out": 0,
            "latency_ms": 0.0,
            "ttft_ms": 0.0,
        }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_prompt(
    prompt: str,
    models: list[str],
    temperature: float = 0.7,
    max_tokens: int = 1024,
) -> list[dict[str, Any]]:
    """Run *prompt* against every model in *models* concurrently.

    Returns a list of result dicts, one per model:
        {"model", "response", "tokens_in", "tokens_out", "cost",
         "latency_ms", "ttft_ms"}
    """
    results: list[dict[str, Any]] = [{}] * len(models)
    lock = threading.Lock()

    def _worker(idx: int, model: str) -> None:
        result = _call_model(model, prompt, temperature, max_tokens)
        cost = _estimate_cost(model, result["tokens_in"], result["tokens_out"])
        entry = {
            "model": model,
            "response": result["response"],
            "tokens_in": result["tokens_in"],
            "tokens_out": result["tokens_out"],
            "cost": cost,
            "latency_ms": result["latency_ms"],
            "ttft_ms": result["ttft_ms"],
        }
        with lock:
            results[idx] = entry

    threads: list[threading.Thread] = []
    for i, model_name in enumerate(models):
        t = threading.Thread(target=_worker, args=(i, model_name), daemon=True)
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    return results


# ---------------------------------------------------------------------------
# Session persistence
# ---------------------------------------------------------------------------

def save_session(
    prompt: str,
    results: list[dict[str, Any]],
    session_id: str | None = None,
) -> dict[str, Any]:
    """Save a playground session to disk."""
    PLAYGROUND_DIR.mkdir(parents=True, exist_ok=True)
    if not session_id:
        session_id = str(uuid.uuid4())[:8]
    session_id = _validate_session_id(session_id)
    session: dict[str, Any] = {
        "session_id": session_id,
        "prompt": prompt,
        "results": results,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    path = PLAYGROUND_DIR / f"{session_id}.json"
    path.write_text(json.dumps(session, indent=2))
    return session


def list_sessions() -> list[dict[str, Any]]:
    """List all saved sessions (newest first)."""
    PLAYGROUND_DIR.mkdir(parents=True, exist_ok=True)
    sessions: list[dict[str, Any]] = []
    for f in sorted(PLAYGROUND_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(f.read_text())
            prompt_text = data.get("prompt", "")
            sessions.append({
                "session_id": data.get("session_id"),
                "prompt": (prompt_text[:80] + "...") if len(prompt_text) > 80 else prompt_text,
                "models": [r.get("model") for r in data.get("results", [])],
                "timestamp": data.get("timestamp"),
            })
        except (json.JSONDecodeError, OSError):
            pass
    return sessions


def get_session(session_id: str) -> dict[str, Any] | None:
    """Get a single session by ID."""
    try:
        session_id = _validate_session_id(session_id)
    except ValueError:
        return None
    path = PLAYGROUND_DIR / f"{session_id}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def delete_session(session_id: str) -> bool:
    """Delete a session."""
    try:
        session_id = _validate_session_id(session_id)
    except ValueError:
        return False
    path = PLAYGROUND_DIR / f"{session_id}.json"
    if path.exists():
        path.unlink()
        return True
    return False
