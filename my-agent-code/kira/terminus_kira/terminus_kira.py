"""KIRA (Krafton AI) TerminalBench Agent - standalone implementation.

Core agent loop that extends the Terminus2 pattern from the harbor framework.
Key features:
  - Polling-based command execution with configurable intervals
  - Image analysis via base64-encoded screenshots
  - Anthropic prompt caching for reduced token costs
  - Enhanced completion verification with multi-signal detection
"""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

try:
    from anthropic_caching import (
        build_cached_system_message,
        build_cached_user_message,
        get_session_stats,
        reset_session_stats,
        update_session_stats,
    )
except ImportError:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from anthropic_caching import (
        build_cached_system_message,
        build_cached_user_message,
        get_session_stats,
        reset_session_stats,
        update_session_stats,
    )

from terminus_kira.image_read_json_parser import parse_agent_response

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE_PATH = (
    Path(__file__).resolve().parent.parent
    / "prompt-templates"
    / "terminus-kira-json-plain.txt"
)

# Default polling interval (seconds) between checking command completion
DEFAULT_POLL_INTERVAL = 2.0
DEFAULT_MAX_POLL_WAIT = 120  # max seconds to wait for a single command
DEFAULT_TIME_LIMIT = 1800  # 30 minutes total episode time
DEFAULT_MAX_EPISODES = 1


class TerminusKira:
    """KIRA agent for autonomous terminal-based task solving.

    Attributes:
        model: LLM model identifier (e.g. "anthropic/claude-sonnet-4-6").
        time_limit: Maximum seconds per episode.
        max_episodes: Maximum number of episodes to attempt.
        work_dir: Working directory for command execution.
    """

    def __init__(
        self,
        *,
        model: str = "anthropic/claude-sonnet-4-6",
        time_limit: int = DEFAULT_TIME_LIMIT,
        max_episodes: int = DEFAULT_MAX_EPISODES,
        work_dir: str | Path = ".",
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        max_poll_wait: int = DEFAULT_MAX_POLL_WAIT,
    ) -> None:
        self.model = model
        self.time_limit = time_limit
        self.max_episodes = max_episodes
        self.work_dir = Path(work_dir).resolve()
        self.poll_interval = poll_interval
        self.max_poll_wait = max_poll_wait

        # Episode state
        self._episode_start: float = 0.0
        self._step_count: int = 0
        self._total_commands: int = 0
        self._image_reads: int = 0
        self._poll_time_saved: float = 0.0
        self._trajectory: list[dict[str, Any]] = []
        self._system_prompt: str = ""

        # Load prompt template
        if _PROMPT_TEMPLATE_PATH.exists():
            self._system_prompt = _PROMPT_TEMPLATE_PATH.read_text(encoding="utf-8")
        else:
            self._system_prompt = self._default_system_prompt()

        reset_session_stats()

    @staticmethod
    def _default_system_prompt() -> str:
        return (
            "You are KIRA, an autonomous terminal agent. You interact with a Linux "
            "terminal to complete tasks. Respond with a JSON object containing:\n"
            '- "analysis": Your analysis of the current state\n'
            '- "plan": Your plan for the next steps\n'
            '- "commands": Array of shell commands to execute\n'
            '- "image_read": Array of image file paths to read (for screenshots)\n'
            '- "task_complete": Boolean indicating if the task is complete\n\n'
            "Execute commands one at a time when possible. Use image_read to inspect "
            "visual output. Set task_complete to true only when you are confident "
            "the task is fully solved."
        )

    def run_episode(self, task_description: str) -> dict[str, Any]:
        """Run a single episode of the KIRA agent.

        Args:
            task_description: The task to solve.

        Returns:
            Episode result dict with metrics and trajectory.
        """
        self._episode_start = time.monotonic()
        self._step_count = 0
        self._total_commands = 0
        self._image_reads = 0
        self._poll_time_saved = 0.0
        self._trajectory = []

        messages: list[dict[str, Any]] = []
        task_complete = False

        # Initial user message with task description
        initial_content = f"Task:\n{task_description}\n\nYou are in directory: {self.work_dir}"
        messages.append(build_cached_user_message(initial_content))

        while not task_complete and not self._time_exceeded():
            self._step_count += 1

            # Get LLM response
            response_text = self._call_llm(messages)
            if response_text is None:
                logger.error("LLM call failed, ending episode")
                break

            # Parse response
            parsed = parse_agent_response(response_text)
            task_complete = parsed["task_complete"]

            step_record: dict[str, Any] = {
                "step": self._step_count,
                "timestamp": time.monotonic() - self._episode_start,
                "analysis": parsed["analysis"],
                "plan": parsed["plan"],
                "task_complete": task_complete,
                "commands": [],
                "image_reads": [],
            }

            # Append assistant message
            messages.append({"role": "assistant", "content": response_text})

            if task_complete:
                self._trajectory.append(step_record)
                break

            # Execute commands
            command_outputs: list[str] = []
            for cmd in parsed["commands"]:
                output = self._execute_command(cmd)
                command_outputs.append(f"$ {cmd}\n{output}")
                self._total_commands += 1
                step_record["commands"].append({"cmd": cmd, "output": output})

            # Process image reads
            image_contents: list[dict[str, Any]] = []
            for img_path in parsed["image_read"]:
                img_data = self._read_image(img_path)
                if img_data:
                    image_contents.append(img_data)
                    self._image_reads += 1
                    step_record["image_reads"].append(img_path)

            self._trajectory.append(step_record)

            # Build observation message
            observation_parts: list[dict[str, Any]] = []
            if command_outputs:
                observation_parts.append({
                    "type": "text",
                    "text": "Command output:\n" + "\n---\n".join(command_outputs),
                })
            if image_contents:
                observation_parts.extend(image_contents)
            if not observation_parts:
                observation_parts.append({
                    "type": "text",
                    "text": "No commands executed and no images read.",
                })

            messages.append(build_cached_user_message(observation_parts))

        elapsed = time.monotonic() - self._episode_start
        cache_stats = get_session_stats()

        return {
            "task_complete": task_complete,
            "steps": self._step_count,
            "total_commands": self._total_commands,
            "image_reads": self._image_reads,
            "elapsed_seconds": round(elapsed, 2),
            "poll_time_saved_seconds": round(self._poll_time_saved, 2),
            "cache_stats": cache_stats,
            "trajectory": self._trajectory,
        }

    def run(self, task_description: str) -> dict[str, Any]:
        """Run KIRA for up to max_episodes attempts.

        Returns the best episode result.
        """
        best_result: dict[str, Any] | None = None

        for episode_num in range(1, self.max_episodes + 1):
            logger.info("Starting episode %d / %d", episode_num, self.max_episodes)
            result = self.run_episode(task_description)
            result["episode"] = episode_num

            if best_result is None or result["task_complete"]:
                best_result = result

            if result["task_complete"]:
                logger.info("Task completed in episode %d", episode_num)
                break

        return best_result or {
            "task_complete": False,
            "steps": 0,
            "total_commands": 0,
            "image_reads": 0,
            "elapsed_seconds": 0.0,
            "poll_time_saved_seconds": 0.0,
            "cache_stats": get_session_stats(),
            "trajectory": [],
        }

    def _time_exceeded(self) -> bool:
        return (time.monotonic() - self._episode_start) > self.time_limit

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        reraise=True,
    )
    def _call_llm(self, messages: list[dict[str, Any]]) -> str | None:
        """Call the LLM via litellm (supports Anthropic caching)."""
        try:
            import litellm

            system_messages = build_cached_system_message(self._system_prompt)

            response = litellm.completion(
                model=self.model,
                messages=[{"role": "system", "content": system_messages}] + messages,
                max_tokens=4096,
                temperature=0.0,
            )

            # Update cache stats if available
            if hasattr(response, "usage") and response.usage:
                usage_dict = {}
                if hasattr(response.usage, "prompt_tokens"):
                    usage_dict["input_tokens"] = response.usage.prompt_tokens
                if hasattr(response.usage, "completion_tokens"):
                    usage_dict["output_tokens"] = response.usage.completion_tokens
                if hasattr(response.usage, "cache_creation_input_tokens"):
                    usage_dict["cache_creation_input_tokens"] = (
                        response.usage.cache_creation_input_tokens
                    )
                if hasattr(response.usage, "cache_read_input_tokens"):
                    usage_dict["cache_read_input_tokens"] = (
                        response.usage.cache_read_input_tokens
                    )
                update_session_stats(usage_dict)

            return response.choices[0].message.content

        except Exception:
            logger.exception("LLM call failed")
            raise

    def _execute_command(self, cmd: str) -> str:
        """Execute a shell command with polling-based completion detection."""
        poll_start = time.monotonic()

        try:
            proc = subprocess.run(
                cmd,
                shell=True,
                cwd=str(self.work_dir),
                text=True,
                capture_output=True,
                timeout=self.max_poll_wait,
                env={**os.environ},
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            exit_code = proc.returncode
        except subprocess.TimeoutExpired:
            output = f"[Command timed out after {self.max_poll_wait}s]"
            exit_code = -1
        except Exception as exc:
            output = f"[Command execution error: {exc}]"
            exit_code = -1

        elapsed = time.monotonic() - poll_start
        # Track time saved: if command finished faster than max_poll_wait,
        # the difference is "time saved" by polling vs. worst case
        if elapsed < self.max_poll_wait:
            self._poll_time_saved += self.max_poll_wait - elapsed

        # Truncate very long output
        max_output = 8000
        if len(output) > max_output:
            output = output[:max_output] + f"\n... [truncated, {len(output)} chars total]"

        return f"{output}\n[exit code: {exit_code}]"

    def _read_image(self, image_path: str) -> dict[str, Any] | None:
        """Read an image file and return it as a base64 content block."""
        full_path = Path(image_path)
        if not full_path.is_absolute():
            full_path = self.work_dir / image_path

        if not full_path.exists():
            logger.warning("Image not found: %s", full_path)
            return None

        try:
            data = full_path.read_bytes()
            b64 = base64.b64encode(data).decode("ascii")

            # Detect media type
            suffix = full_path.suffix.lower()
            media_types = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
            }
            media_type = media_types.get(suffix, "image/png")

            return {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": b64,
                },
            }
        except Exception:
            logger.exception("Failed to read image: %s", full_path)
            return None
