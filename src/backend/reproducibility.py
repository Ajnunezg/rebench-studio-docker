"""Environment snapshot capture for reproducible runs."""

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def capture_snapshot(run_root: Path | None = None, target_dir: Path | None = None) -> dict[str, Any]:
    """Capture environment snapshot at run start.

    Args:
        run_root: If provided, write snapshot JSON to this directory.
        target_dir: Agent codebase directory. Defaults to TARGET_CODEBASE env,
                    then /app/target if it exists, else cwd.
    """
    if target_dir is None:
        env_target = os.environ.get("TARGET_CODEBASE")
        if env_target:
            target_dir = Path(env_target)
        else:
            docker_target = Path("/app/target")
            target_dir = docker_target if docker_target.exists() else Path.cwd()

    rebench_dir = Path(__file__).parent.parent.parent

    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "rebench_version": _get_rebench_version(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "timezone": time.tzname,
        "docker_image": os.environ.get("REBENCH_DOCKER_IMAGE") or None,
        "agent_commit": _get_git_sha(target_dir) if target_dir.exists() else None,
        "rebench_commit": _get_git_sha(rebench_dir) if rebench_dir.exists() else None,
        "installed_packages": _get_installed_packages(),
        "env_config": {
            k: "***SET***" for k in sorted(os.environ.keys())
            if k.startswith("REBENCH_") or k in ("MODEL", "WORKERS")
        },
    }
    if run_root:
        _write_atomic(run_root / "environment_snapshot.json", snapshot)
    return snapshot


def diff_snapshots(snap_a: dict, snap_b: dict) -> dict[str, Any]:
    """Compare two environment snapshots and return structured diff with severity."""
    diffs: dict[str, Any] = {}

    compare_fields = [
        ("python_version", "Python version"),
        ("platform", "Platform"),
        ("timezone", "Timezone"),
        ("docker_image", "Docker image"),
        ("rebench_version", "Rebench version"),
        ("rebench_commit", "Rebench commit"),
        ("agent_commit", "Agent commit"),
    ]

    for field, label in compare_fields:
        a_val = snap_a.get(field)
        b_val = snap_b.get(field)
        if a_val != b_val:
            diffs[field] = {"label": label, "before": a_val, "after": b_val}

    # Package diff
    pkg_a = {p["name"]: p["version"] for p in snap_a.get("installed_packages", [])}
    pkg_b = {p["name"]: p["version"] for p in snap_b.get("installed_packages", [])}
    pkg_changes: dict[str, dict[str, str | None]] = {}
    for name in sorted(set(pkg_a) | set(pkg_b)):
        va, vb = pkg_a.get(name), pkg_b.get(name)
        if va != vb:
            pkg_changes[name] = {"before": va, "after": vb}
    if pkg_changes:
        diffs["packages"] = pkg_changes

    # Classify severity
    severity = "none"
    if diffs:
        severity = "info"
    if any(k in diffs for k in ("python_version", "agent_commit", "docker_image")):
        severity = "warning"
    py_diff = diffs.get("python_version")
    if py_diff and py_diff["before"] and py_diff["after"]:
        if str(py_diff["before"]).split(".")[0] != str(py_diff["after"]).split(".")[0]:
            severity = "critical"

    return {
        "has_drift": bool(diffs),
        "severity": severity,
        "diffs": diffs,
    }


def check_drift(run_root: Path, results_root: Path) -> dict[str, Any] | None:
    """Compare current snapshot against most recent prior run. Returns drift report or None."""
    current_snap_path = run_root / "environment_snapshot.json"
    if not current_snap_path.exists():
        return None

    current = json.loads(current_snap_path.read_text())

    prior_snapshot = _find_latest_prior_snapshot(results_root, exclude=run_root)
    if prior_snapshot is None:
        return None

    prior = json.loads(prior_snapshot.read_text())
    drift = diff_snapshots(prior, current)

    if not drift["has_drift"]:
        return None

    drift["compared_against"] = prior_snapshot.parent.name
    drift["drift_detected"] = True
    drift["previous_snapshot_date"] = prior.get("captured_at")
    drift["current_snapshot_date"] = current.get("captured_at")
    drift["message"] = _format_drift_message(drift["diffs"], prior_snapshot.parent.name)

    _write_atomic(run_root / "reproducibility_warnings.json", drift)
    _print_drift_warning(drift)

    return drift


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _write_atomic(path: Path, data: dict[str, Any]) -> None:
    """Atomically write JSON data to a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=True)
            f.write("\n")
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _print_drift_warning(drift: dict[str, Any]) -> None:
    """Print a human-readable drift warning to stderr."""
    severity = drift["severity"].upper()
    prev_run = drift.get("compared_against", "unknown")

    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  ENVIRONMENT DRIFT DETECTED [{severity}]", file=sys.stderr)
    print(f"  Compared against: {prev_run}", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)

    for field, change in drift["diffs"].items():
        if field == "packages":
            for pkg, versions in change.items():
                prev = versions.get("before") or "not installed"
                curr = versions.get("after") or "removed"
                print(f"  Package: {pkg} {prev} -> {curr}", file=sys.stderr)
        else:
            print(f"  {change.get('label', field)}: {change['before']} -> {change['after']}", file=sys.stderr)

    print(f"{'='*60}\n", file=sys.stderr)


def _get_rebench_version() -> str:
    """Read version from pyproject.toml or fallback to git describe."""
    pyproject = Path(__file__).parent.parent.parent / "pyproject.toml"
    if pyproject.exists():
        for line in pyproject.read_text().splitlines():
            if line.strip().startswith("version"):
                return line.split("=")[1].strip().strip('"')
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            capture_output=True, text=True, timeout=5,
            cwd=Path(__file__).parent,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _get_installed_packages() -> list[dict[str, str]]:
    """Get pip freeze output as structured data."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "freeze", "--local"],
            capture_output=True, text=True, timeout=10,
        )
        packages = []
        for line in result.stdout.strip().split("\n"):
            if "==" in line:
                name, version = line.split("==", 1)
                packages.append({"name": name, "version": version})
        return packages
    except Exception:
        return []


def _get_git_sha(path: Path) -> str | None:
    """Get git commit SHA for a directory."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=5, cwd=path,
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except Exception:
        return None


def _find_latest_prior_snapshot(results_root: Path, exclude: Path) -> Path | None:
    """Find the most recent environment_snapshot.json, excluding the current run."""
    candidates = []
    for snap in results_root.glob("*/environment_snapshot.json"):
        if snap.parent.resolve() != exclude.resolve():
            candidates.append(snap)
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _format_drift_message(diffs: dict[str, Any], prior_run: str) -> str:
    """Build a human-readable drift summary."""
    lines = [f"Environment drift detected compared to run '{prior_run}':"]
    for field, info in diffs.items():
        if field == "packages":
            count = len(info)
            lines.append(f"  {count} package(s) changed")
            for pkg, change in list(info.items())[:5]:
                lines.append(f"    - {pkg}: {change['before'] or '(new)'} -> {change['after'] or '(removed)'}")
            if count > 5:
                lines.append(f"    ... and {count - 5} more")
        else:
            lines.append(f"  {info['label']}: {info['before'] or '?'} -> {info['after'] or '?'}")
    return "\n".join(lines)
