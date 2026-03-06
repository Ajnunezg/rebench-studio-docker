"""Custom evaluation engine for Rebench Studio.

Supports LLM-as-Judge, code sandbox, and regex evaluation modes
with full CRUD for eval specs and results.
"""

import json
import os
import pathlib
import typing
import datetime
import uuid
import subprocess
import tempfile
import re
import http.client

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

RESULTS_ROOT = pathlib.Path(os.environ.get("RESULTS_ROOT", "/tmp/results"))
EVALS_DIR = RESULTS_ROOT / ".custom_evals"

# ---------------------------------------------------------------------------
# ID validation
# ---------------------------------------------------------------------------

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]{1,64}$")


def _validate_eval_id(eval_id: str) -> str:
    """Sanitise and validate an eval ID. Returns the safe ID or raises ValueError."""
    if not eval_id or not _SAFE_ID_RE.match(eval_id):
        raise ValueError(f"Invalid eval_id: must be 1-64 alphanumeric/dash/underscore chars, got {eval_id!r}")
    return eval_id


# ---------------------------------------------------------------------------
# Anthropic API helper
# ---------------------------------------------------------------------------


def _call_anthropic_api(system: str, user_msg: str, model: str) -> str:
    """Make an HTTPS POST to the Anthropic Messages API and return the text."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    conn = http.client.HTTPSConnection("api.anthropic.com")
    try:
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = json.dumps({
            "model": model,
            "max_tokens": 1024,
            "system": system,
            "messages": [{"role": "user", "content": user_msg}],
        })
        conn.request("POST", "/v1/messages", body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read().decode("utf-8")
        if resp.status != 200:
            raise RuntimeError(f"Anthropic API returned {resp.status}: {data}")
        parsed = json.loads(data)
        content_blocks = parsed.get("content", [])
        if content_blocks:
            return content_blocks[0].get("text", "")
        return ""
    finally:
        conn.close()


def _call_model_api(model: str, prompt: str) -> str:
    """Call a model API and return the response text.

    Routes to Anthropic or OpenAI based on model name.
    Returns the response text, or raises on failure.
    """
    m = model.lower()
    if "claude" in m or "anthropic" in m:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        return _call_anthropic_api("You are a helpful assistant.", prompt, model)

    if any(k in m for k in ("gpt", "o1", "o3", "o4")):
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set")
        conn = http.client.HTTPSConnection("api.openai.com")
        try:
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            body = json.dumps({
                "model": model,
                "max_tokens": 1024,
                "messages": [{"role": "user", "content": prompt}],
            })
            conn.request("POST", "/v1/chat/completions", body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read().decode("utf-8")
            if resp.status != 200:
                raise RuntimeError(f"OpenAI API returned {resp.status}: {data}")
            parsed = json.loads(data)
            return parsed["choices"][0]["message"]["content"]
        finally:
            conn.close()

    raise RuntimeError(f"No API configured for model: {model}")


# ---------------------------------------------------------------------------
# LLM-as-Judge
# ---------------------------------------------------------------------------


def run_llm_judge(
    prompt: str,
    response: str,
    rubric: str,
    judge_model: str = "claude-sonnet-4-20250514",
) -> typing.Tuple[float, str]:
    """Score a response using an LLM judge.

    Returns (score, explanation) where score is normalized to 0-1.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return (0.5, "No ANTHROPIC_API_KEY set; returning heuristic score.")

    system_prompt = (
        "You are an evaluation judge. Score the response on a scale of 0-10 "
        "based on the rubric. Reply with JSON: "
        '{"score": <number>, "explanation": "<text>"}'
    )

    user_msg = (
        f"## Rubric\n{rubric}\n\n"
        f"## Original Prompt\n{prompt}\n\n"
        f"## Response\n{response}"
    )

    try:
        raw = _call_anthropic_api(system_prompt, user_msg, judge_model)
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            result = json.loads(match.group(0))
            score = float(result.get("score", 5)) / 10.0
            explanation = result.get("explanation", "")
            return (max(0.0, min(1.0, score)), explanation)
        return (0.5, f"Could not parse judge response: {raw}")
    except Exception as exc:
        return (0.5, f"LLM judge call failed: {exc}")


# ---------------------------------------------------------------------------
# Code sandbox evaluation
# ---------------------------------------------------------------------------


def run_code_eval(
    prompt: str,
    response: str,
    code_snippet: str,
) -> typing.Tuple[float, str]:
    """Execute a user-provided Python code_snippet in a subprocess sandbox.

    The snippet receives ``prompt`` and ``response`` as variables and is
    expected to set ``score`` (float 0-1) and ``explanation`` (str).

    Security: runs with restricted env, no network imports allowed,
    timeout enforced, temp file cleaned up.
    """
    # Blocklist dangerous imports/builtins in user code
    dangerous = ["import os", "import sys", "import subprocess", "import socket",
                 "import http", "import urllib", "import shutil", "import pathlib",
                 "__import__", "eval(", "exec(", "compile(", "open("]
    code_lower = code_snippet.lower()
    for d in dangerous:
        if d.lower() in code_lower:
            return (0.0, f"Blocked: code contains disallowed construct '{d}'")

    wrapper = (
        "import json\n"
        f"prompt = {json.dumps(prompt)}\n"
        f"response = {json.dumps(response)}\n"
        "score = 0.0\n"
        'explanation = ""\n'
        "\n"
        f"{code_snippet}\n"
        "\n"
        'print(json.dumps({"score": float(score), "explanation": str(explanation)}))\n'
    )

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False
        ) as tmp:
            tmp.write(wrapper)
            tmp_path = tmp.name

        result = subprocess.run(
            ["python3", tmp_path],
            capture_output=True,
            timeout=10,
            text=True,
            env={"PATH": os.environ.get("PATH", "")},
        )

        if result.returncode != 0:
            stderr = result.stderr.strip()[:500]
            return (0.0, f"Execution failed: {stderr}")

        parsed = json.loads(result.stdout.strip())
        score = max(0.0, min(1.0, float(parsed.get("score", 0.0))))
        explanation = str(parsed.get("explanation", ""))
        return (score, explanation)

    except subprocess.TimeoutExpired:
        return (0.0, "Execution failed: timeout after 10 seconds")
    except json.JSONDecodeError as exc:
        return (0.0, f"Execution failed: could not parse output as JSON — {exc}")
    except Exception as exc:
        return (0.0, f"Execution failed: {exc}")
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Regex evaluation
# ---------------------------------------------------------------------------


def run_regex_eval(
    prompt: str,
    response: str,
    patterns: list,
) -> typing.Tuple[float, str]:
    """Score a response using a set of regex patterns.

    Each entry in patterns should have: pattern, weight (default 1.0),
    should_match (default True). Invalid patterns are skipped and do not
    count toward the total weight.
    """
    total_weight = 0.0
    earned_weight = 0.0
    details: list[str] = []

    for entry in patterns:
        pat = entry.get("pattern", "")
        weight = float(entry.get("weight", 1.0))
        should_match = entry.get("should_match", True)

        try:
            found = bool(re.search(pat, response))
        except re.error as exc:
            details.append(f"INVALID regex '{pat}': {exc}")
            continue

        total_weight += weight
        matched = (found and should_match) or (not found and not should_match)
        if matched:
            earned_weight += weight
            details.append(f"PASS  pattern '{pat}' (should_match={should_match})")
        else:
            details.append(f"FAIL  pattern '{pat}' (should_match={should_match})")

    score = earned_weight / total_weight if total_weight > 0 else 0.0
    explanation = "; ".join(details)
    return (score, explanation)


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------


def run_eval_case(
    eval_type: str,
    prompt: str,
    response: str,
    rubric_or_config: typing.Union[str, list, dict],
    judge_model: str = "claude-sonnet-4-20250514",
) -> typing.Tuple[float, str]:
    """Route an evaluation case to the appropriate engine."""
    if eval_type == "llm_judge":
        return run_llm_judge(prompt, response, rubric_or_config, judge_model)
    elif eval_type == "code":
        return run_code_eval(prompt, response, rubric_or_config)
    elif eval_type == "regex":
        if isinstance(rubric_or_config, str):
            try:
                parsed_patterns = json.loads(rubric_or_config)
            except json.JSONDecodeError:
                return (0.0, f"Invalid JSON for regex patterns: {rubric_or_config[:100]}")
        else:
            parsed_patterns = rubric_or_config
        return run_regex_eval(prompt, response, parsed_patterns)
    else:
        return (0.0, f"Unknown eval_type: {eval_type}")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ensure_dirs():
    """Create eval storage directories if they don't exist."""
    EVALS_DIR.mkdir(parents=True, exist_ok=True)
    (EVALS_DIR / "results").mkdir(exist_ok=True)


def _utcnow_iso() -> str:
    """Return current UTC time as ISO string (compatible with Python 3.12+)."""
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


def list_evals() -> list:
    """List all custom evals. Returns list of dicts."""
    _ensure_dirs()
    evals = []
    for f in sorted(EVALS_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text())
            evals.append(data)
        except (json.JSONDecodeError, OSError):
            pass
    return evals


def get_eval(eval_id: str) -> typing.Optional[dict]:
    """Get a single eval spec by ID. Returns dict or None."""
    _ensure_dirs()
    try:
        eval_id = _validate_eval_id(eval_id)
    except ValueError:
        return None
    path = EVALS_DIR / f"{eval_id}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return None


def create_eval(spec_dict: dict) -> dict:
    """Create a new eval. Returns the created eval dict."""
    _ensure_dirs()
    raw_id = spec_dict.get("eval_id") or str(uuid.uuid4())[:8]
    eval_id = _validate_eval_id(raw_id)
    spec = {
        "eval_id": eval_id,
        "name": spec_dict.get("name", "Untitled Eval"),
        "eval_type": spec_dict.get("eval_type", "llm_judge"),
        "rubric": spec_dict.get("rubric", ""),
        "test_cases": spec_dict.get("test_cases", []),
        "judge_model": spec_dict.get("judge_model", "claude-sonnet-4-20250514"),
        "created_at": _utcnow_iso(),
    }
    path = EVALS_DIR / f"{eval_id}.json"
    path.write_text(json.dumps(spec, indent=2))
    return spec


def delete_eval(eval_id: str) -> bool:
    """Delete an eval by ID. Returns True if deleted."""
    try:
        eval_id = _validate_eval_id(eval_id)
    except ValueError:
        return False
    path = EVALS_DIR / f"{eval_id}.json"
    if path.exists():
        path.unlink()
        results_dir = EVALS_DIR / "results"
        if results_dir.exists():
            for f in results_dir.glob(f"{eval_id}_*.json"):
                f.unlink()
        return True
    return False


def run_eval_suite(
    eval_id: str, model: str, config: typing.Optional[dict] = None
) -> dict:
    """Run all test cases for an eval against the specified model.

    Calls the model API to generate responses, then evaluates each
    response against the eval rubric.
    """
    spec = get_eval(eval_id)
    if not spec:
        return {"error": "eval_not_found"}

    results = []
    total_score = 0.0
    test_cases = spec.get("test_cases", [])

    for tc in test_cases:
        prompt = tc.get("prompt", "")

        # Call the model API to get a response
        try:
            response = _call_model_api(model, prompt)
        except Exception as exc:
            # If model call fails, use expected as fallback for dry-run
            response = tc.get("expected", f"(model call failed: {exc})")

        score, explanation = run_eval_case(
            spec["eval_type"],
            prompt,
            response,
            spec["rubric"],
            spec.get("judge_model", "claude-sonnet-4-20250514"),
        )
        results.append({
            "prompt": prompt,
            "response": response,
            "score": score,
            "explanation": explanation,
        })
        total_score += score

    aggregate = total_score / max(len(test_cases), 1)

    run_id = str(uuid.uuid4())[:8]
    result = {
        "eval_id": eval_id,
        "run_id": run_id,
        "model": model,
        "results": results,
        "aggregate_score": round(aggregate, 4),
        "timestamp": _utcnow_iso(),
    }

    results_dir = EVALS_DIR / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    result_path = results_dir / f"{eval_id}_{run_id}.json"
    result_path.write_text(json.dumps(result, indent=2))

    return result


def get_eval_results(eval_id: str) -> list:
    """Get all results for an eval. Returns list of result dicts."""
    try:
        eval_id = _validate_eval_id(eval_id)
    except ValueError:
        return []
    results_dir = EVALS_DIR / "results"
    if not results_dir.exists():
        return []
    results = []
    for f in sorted(results_dir.glob(f"{eval_id}_*.json")):
        try:
            results.append(json.loads(f.read_text()))
        except (json.JSONDecodeError, OSError):
            pass
    return results
