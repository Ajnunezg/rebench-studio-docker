"""JSON parser for KIRA agent responses with image_read support.

Parses structured JSON responses from the LLM that follow the KIRA schema:
{
    "analysis": "...",
    "plan": "...",
    "commands": ["cmd1", "cmd2", ...],
    "image_read": ["path1.png", ...],
    "task_complete": false
}
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


def extract_json_block(text: str) -> str | None:
    """Extract JSON from markdown code fences or raw text."""
    # Try ```json ... ``` first
    match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
    if match:
        return match.group(1).strip()

    # Try raw JSON object
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        return match.group(0).strip()

    return None


def parse_agent_response(text: str) -> dict[str, Any]:
    """Parse a KIRA agent JSON response.

    Returns a dict with keys: analysis, plan, commands, image_read, task_complete.
    On parse failure, returns a fallback with the raw text as a single command.
    """
    raw_json = extract_json_block(text)
    if raw_json is None:
        logger.warning("No JSON block found in agent response, using fallback")
        return _fallback_response(text)

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        logger.warning("JSON decode error: %s", exc)
        return _fallback_response(text)

    if not isinstance(parsed, dict):
        logger.warning("Parsed JSON is not a dict")
        return _fallback_response(text)

    return _normalize_response(parsed)


def _normalize_response(data: dict[str, Any]) -> dict[str, Any]:
    """Normalize parsed JSON into the expected schema."""
    commands = data.get("commands", [])
    if isinstance(commands, str):
        commands = [commands]
    elif not isinstance(commands, list):
        commands = []
    commands = [str(c) for c in commands if c]

    image_read = data.get("image_read", [])
    if isinstance(image_read, str):
        image_read = [image_read]
    elif not isinstance(image_read, list):
        image_read = []
    image_read = [str(p) for p in image_read if p]

    task_complete = data.get("task_complete", False)
    if isinstance(task_complete, str):
        task_complete = task_complete.lower() in ("true", "1", "yes")
    else:
        task_complete = bool(task_complete)

    return {
        "analysis": str(data.get("analysis", "")),
        "plan": str(data.get("plan", "")),
        "commands": commands,
        "image_read": image_read,
        "task_complete": task_complete,
    }


def _fallback_response(raw_text: str) -> dict[str, Any]:
    """Create a fallback response when parsing fails."""
    stripped = raw_text.strip()
    commands = [stripped] if stripped else []
    return {
        "analysis": "Parse failed - executing raw text as command",
        "plan": "",
        "commands": commands,
        "image_read": [],
        "task_complete": False,
    }
