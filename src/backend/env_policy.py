"""Shared environment policy for benchmark harness scripts.

The policy keeps child-process environments explicit and bounded:
- API/provider credentials are allow-listed.
- Benchmark/runtime controls are allow-listed via key prefixes.
- `.env` ingestion can be disabled globally via `ITX_DISABLE_DOTENV=1`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Mapping

DOTENV_DISABLE_FLAG = "ITX_DISABLE_DOTENV"

EXACT_ALLOWED_KEYS: frozenset[str] = frozenset(
    {
        "PATH",
        "HOME",
        "USER",
        "LOGNAME",
        "SHELL",
        "LANG",
        "LC_ALL",
        "TERM",
        "COLORTERM",
        "TMPDIR",
        "TMP",
        "TEMP",
        "PWD",
        "CI",
        "GITHUB_ACTIONS",
        "GITHUB_RUN_ID",
        "GITHUB_RUN_ATTEMPT",
        "GITHUB_WORKSPACE",
        "RUNNER_TEMP",
        "RUNNER_TOOL_CACHE",
        "NO_PROXY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONUTF8",
        "VIRTUAL_ENV",
        "PIP_INDEX_URL",
        "PIP_EXTRA_INDEX_URL",
        "UV_CACHE_DIR",
        "CC",
        "CXX",
        "AR",
        "CFLAGS",
        "CXXFLAGS",
        "LDFLAGS",
        "PKG_CONFIG_PATH",
        "LD_LIBRARY_PATH",
        "DYLD_LIBRARY_PATH",
        "SDKROOT",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "SWEREX_AUTH_TOKEN",
        "OPENROUTER_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "TAVILY_API_KEY",
        "FIREWORKS_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GEMINI_API_KEY",
        "MISTRAL_API_KEY",
        "COHERE_API_KEY",
        "TOGETHER_API_KEY",
        "XAI_API_KEY",
        "AWS_REGION",
        "AWS_DEFAULT_REGION",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_DEPLOYMENT_NAME",
    }
)

ALLOWED_PREFIXES: tuple[str, ...] = (
    "ITX_",
    "CARGO_",
    "RUST_",
)


def _is_truthy(raw: str | None) -> bool:
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_dotenv(path: Path) -> dict[str, str]:
    """Load a minimal KEY=VALUE .env file."""
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _is_allowed_key(key: str) -> bool:
    return key in EXACT_ALLOWED_KEYS or any(key.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def filter_allowed_env(source: Mapping[str, str | None]) -> dict[str, str]:
    """Return only allow-listed key/value pairs from the provided mapping."""
    env: dict[str, str] = {}
    for key, value in source.items():
        if not _is_allowed_key(key):
            continue
        if value is None:
            continue
        candidate = value if isinstance(value, str) else str(value)
        if not candidate:
            continue
        env[key] = candidate
    return env


def infer_active_docker_host(env: dict[str, str]) -> str:
    """Infer a stable Docker host, preferring active context or Desktop socket."""
    explicit_host = str(env.get("DOCKER_HOST", "")).strip()
    if explicit_host:
        return explicit_host

    context_name = str(env.get("DOCKER_CONTEXT", "")).strip()
    if not context_name:
        try:
            shown = subprocess.run(
                ["docker", "context", "show"],
                check=False,
                capture_output=True,
                text=True,
                env=env,
                timeout=5,
            )
            if shown.returncode == 0:
                context_name = (shown.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            context_name = ""

    if context_name:
        try:
            inspected = subprocess.run(
                [
                    "docker",
                    "context",
                    "inspect",
                    context_name,
                    "--format",
                    "{{ (index .Endpoints \"docker\").Host }}",
                ],
                check=False,
                capture_output=True,
                text=True,
                env=env,
                timeout=5,
            )
            if inspected.returncode == 0:
                host = (inspected.stdout or "").strip()
                if host:
                    return host
        except (OSError, subprocess.TimeoutExpired):
            pass

    desktop_socket = Path.home() / ".docker" / "run" / "docker.sock"
    if desktop_socket.exists():
        return f"unix://{desktop_socket.as_posix()}"

    colima_socket = Path.home() / ".colima" / "default" / "docker.sock"
    if colima_socket.exists():
        return f"unix://{colima_socket.as_posix()}"
    return ""


def _prepend_path_entries(env: dict[str, str], entries: list[Path]) -> None:
    current_path = env.get("PATH", "")
    current_parts = [part for part in current_path.split(":") if part]
    prepend_parts: list[str] = []
    for entry in entries:
        if not entry.exists():
            continue
        candidate = entry.as_posix()
        if candidate in current_parts or candidate in prepend_parts:
            continue
        prepend_parts.append(candidate)
    if not prepend_parts:
        return
    env["PATH"] = ":".join([*prepend_parts, *current_parts])


def _with_repo_bin_paths(env: dict[str, str], source_dir: Path) -> None:
    candidates = [
        source_dir / ".venvs" / "terminal-bench-py312" / "bin",
        source_dir / ".venv-bench" / "bin",
        source_dir / ".venvs" / "harbor" / "bin",
        source_dir / ".local-bin",
    ]
    _prepend_path_entries(env, candidates)


def build_bench_env(source_dir: Path, *, include_local_bin: bool) -> dict[str, str]:
    """Build a bounded child-process environment for benchmark scripts."""
    env = filter_allowed_env(os.environ)

    if not _is_truthy(os.environ.get(DOTENV_DISABLE_FLAG)):
        for key, value in load_dotenv(source_dir / ".env").items():
            if _is_allowed_key(key):
                env[key] = value

    if include_local_bin:
        _with_repo_bin_paths(env, source_dir)

    docker_host = infer_active_docker_host(env)
    if docker_host and not str(env.get("DOCKER_HOST", "")).strip():
        env["DOCKER_HOST"] = docker_host
    return env
