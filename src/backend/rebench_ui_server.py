#!/usr/bin/env python3
"""Dedicated dashboard for SWE-rebench council runs and live dmux evidence streams."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from deploy_status import check_deploy_status, print_deploy_status


DEFAULT_RESULTS_ROOT = Path("results").resolve()


def _read_text(path: Path, max_chars: int | None = None) -> str:
    if not path.exists():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace")
    if max_chars is not None and len(text) > max_chars:
        return text[:max_chars] + "…"
    return text


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def _read_jsonl(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict):
                items.append(item)
            if limit and len(items) >= limit:
                break
    return items


def _provider_from_model(model_name: str) -> str:
    value = model_name.lower()
    if "gpt" in value or "openai" in value or "o1" in value or "o3" in value:
        return "openai"
    if "claude" in value or "anthropic" in value:
        return "anthropic"
    if "gemini" in value or "gemma" in value or "google" in value:
        return "google"
    if "llama" in value:
        return "meta"
    if "deepseek" in value:
        return "deepseek"
    if "qwen" in value:
        return "qwen"
    if "mistral" in value:
        return "mistral"
    return "unknown"


def _safe_run_root(results_root: Path, run_id: str) -> Path:
    run_root = (results_root / run_id).resolve()
    if not str(run_root).startswith(str(results_root.resolve()) + str(Path("/"))):
        raise ValueError("invalid run id")
    return run_root


def _load_run_payload(results_root: Path, run_root: Path) -> dict[str, Any]:
    summary_path = run_root / "rebench_v2_autonomous_summary.json"
    legacy_summary_path = run_root / "summary.json"
    summary = _read_json(summary_path) or _read_json(legacy_summary_path)

    run_id = summary.get("run_id") or run_root.name
    model = summary.get("model", "")
    dmux = summary.get("dmux_council", {}) if isinstance(summary.get("dmux_council"), dict) else {}
    output_paths = dmux.get("output_paths", {})
    if not isinstance(output_paths, dict):
        output_paths = {}
    council_dir = run_root / "rebench" / "council"

    dispatch_report_path = Path(output_paths.get("dmux_dispatch_report", str(council_dir / "dmux_dispatch_report.json")))
    if not dispatch_report_path.exists():
        dispatch_report_path = council_dir / "council_dispatch_report.json"

    dispatch_report = _read_json(dispatch_report_path)
    target = dispatch_report.get("target", {})
    pane_id = ""
    if isinstance(target, dict):
        pane_id = str(target.get("pane_id", "")).strip()

    focus_groups = _read_json(council_dir / "council_focus.json").get("focus_groups", [])
    if not isinstance(focus_groups, list):
        focus_groups = []

    packets_preview = _read_jsonl(council_dir / "council_packets.jsonl", limit=30)
    prompt_text = _read_text(council_dir / "council_prompt.md", max_chars=8000)
    dispatch_exerpt = _read_text(council_dir / "council_top_capture_excerpt.txt", max_chars=12000)

    council_plan = _read_json(council_dir / "council_plan.json")
    ranked_tweaks = council_plan.get("ranked_tweaks", []) if isinstance(council_plan, dict) else []
    if not isinstance(ranked_tweaks, list):
        ranked_tweaks = []

    raw_results_path = summary.get("raw_results_path", str(run_root / "rebench" / "raw_results.merged.jsonl"))
    raw_rows = _read_jsonl(Path(raw_results_path), limit=0)
    failed_rows = [row for row in raw_rows if isinstance(row, dict) and row.get("resolved") is not True]

    return {
        "run_id": run_id,
        "run_root": run_root.as_posix(),
        "status": str(summary.get("status", "unknown")),
        "resolved_rebench_dataset": str(summary.get("resolved_rebench_dataset", "")),
        "model": model,
        "provider": _provider_from_model(model),
        "updated_at": summary.get("timestamp", ""),
        "summary_path": summary_path.as_posix() if summary_path.exists() else legacy_summary_path.as_posix(),
        "metrics_path": summary.get("metrics_path", str(run_root / "rebench" / "metrics.json")),
        "preflight_path": summary.get("preflight_path", str(run_root / "rebench_v2_preflight.json")),
        "focus_task_ids": summary.get("focus_task_ids", []),
        "instances": summary.get("instances", {}),
        "usage": summary.get("usage", {}),
        "improvement_backlog": summary.get("improvement_backlog", {}),
        "dmux_council": {
            "status": str(dmux.get("status", "")),
            "packets": int(dmux.get("packets", 0)),
            "focus_groups": int(dmux.get("focus_groups", 0)),
            "selected_packets": int(dmux.get("selected_packets", 0)),
            "top_pane_target": dmux.get("top_pane_target", ""),
            "final_plan_path": dmux.get("final_plan_path", str(council_dir / "council_plan.json")),
            "council_wait_status": str(dmux.get("council_wait_status", "")),
            "dispatch_status": str(dmux.get("dispatch_status", "")),
            "files": {
                "council_dispatch_report": str(dispatch_report_path),
                "council_prompt": str(council_dir / "council_prompt.md"),
                "council_focus": str(council_dir / "council_focus.json"),
                "council_packets": str(council_dir / "council_packets.jsonl"),
                "council_plan": str(council_dir / "council_plan.json"),
                "council_schema": str(council_dir / "council_schema.json"),
                "council_top_capture_excerpt": str(council_dir / "council_top_capture_excerpt.txt"),
            },
            "pane_id": pane_id,
            "dispatch_report": dispatch_report,
        },
        "focus_groups": focus_groups,
        "packet_preview": packets_preview,
        "ranked_tweaks": ranked_tweaks[:25],
        "prompt_text": prompt_text,
        "dispatch_capture_excerpt": dispatch_exerpt,
        "raw_failed_rows": len(failed_rows),
        "raw_total_rows": len(raw_rows),
        "focus_tasks_path": summary.get("focus_tasks_path", str(run_root / "rebench" / "next_focus_task_names.txt")),
    }


def _compute_pass_rate(raw_rows: list[dict[str, Any]]) -> float | None:
    """Compute pass rate from already-loaded raw result rows."""
    if not raw_rows:
        return None
    resolved = sum(1 for r in raw_rows if isinstance(r, dict) and r.get("resolved") is True)
    return round(resolved / len(raw_rows), 4)


def _enumerate_runs(results_root: Path) -> list[dict[str, Any]]:
    if not results_root.exists():
        return []
    items: list[dict[str, Any]] = []
    # Collect pass rates grouped by model for sparkline history
    model_history: dict[str, list[tuple[float, float]]] = {}
    for candidate in results_root.iterdir():
        if not candidate.is_dir():
            continue
        if not (
            (candidate / "rebench_v2_autonomous_summary.json").exists()
            or (candidate / "summary.json").exists()
        ):
            continue
        try:
            payload = _load_run_payload(results_root, candidate)
        except OSError:
            continue
        # Compute pass_rate for this run
        total = payload.get("raw_total_rows", 0)
        failed = payload.get("raw_failed_rows", 0)
        if total > 0:
            pass_rate = round((total - failed) / total, 4)
            payload["pass_rate"] = pass_rate
            model_key = payload.get("model", "unknown")
            try:
                mtime = Path(payload["run_root"]).stat().st_mtime
            except OSError:
                mtime = 0.0
            if model_key not in model_history:
                model_history[model_key] = []
            model_history[model_key].append((mtime, pass_rate))
        items.append(payload)
    items.sort(key=lambda item: Path(item["run_root"]).stat().st_mtime, reverse=True)
    # Sort histories by time and attach sparkline data
    for key in model_history:
        model_history[key].sort(key=lambda x: x[0])
    for item in items:
        model_key = item.get("model", "unknown")
        history = model_history.get(model_key, [])
        item["pass_rate_history"] = [pr for _, pr in history[-10:]]
    return items


def _run_tmux_capture(pane_id: str) -> dict[str, Any]:
    if not pane_id:
        return {
            "status": "pane_unavailable",
            "excerpt": "",
            "marker_seen": False,
        }

    try:
        proc = subprocess.run(
            ["tmux", "capture-pane", "-p", "-t", pane_id, "-S", "-240"],
            text=True,
            check=False,
            capture_output=True,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {
            "status": "tmux_unavailable",
            "excerpt": "",
            "marker_seen": False,
        }
    if proc.returncode != 0:
        return {
            "status": "capture_failed",
            "excerpt": "",
            "marker_seen": False,
            "stderr": (proc.stderr or proc.stdout or "").strip(),
        }
    excerpt = (proc.stdout or "").strip()
    return {
        "status": "ok",
        "excerpt": excerpt,
        "marker_seen": "DMUX_COUNCIL_DONE" in excerpt,
    }


def _run_json_response(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=True)


class RebenchDashboardHandler(BaseHTTPRequestHandler):
    results_root: Path
    assets_root: Path

    def log_message(self, *_: Any) -> None:  # noqa: ANN401
        return

    def _json(self, payload: dict[str, Any], code: int = HTTPStatus.OK) -> None:
        body = _run_json_response(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, relative: str, content_type: str) -> None:
        target = (self.assets_root / relative).resolve()
        if not str(target).startswith(str(self.assets_root.resolve()) + str(Path("/"))):
            self.send_error(403)
            return
        if not target.exists():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        query = urllib.parse.parse_qs(parsed.query)
        if path == "":
            path = "/"

        if path == "/":
            return self._file("index.html", "text/html; charset=utf-8")
        if path.startswith("/assets/"):
            relative = path.removeprefix("/assets/")
            if path.endswith(".css"):
                content_type = "text/css; charset=utf-8"
            elif path.endswith(".svg"):
                content_type = "image/svg+xml"
            else:
                content_type = "text/javascript; charset=utf-8"
            return self._file(relative, content_type)
        if path == "/health":
            return self._json({"status": "ok"})
        if path == "/api/deploy-status":
            status = check_deploy_status(self.results_root)
            return self._json(status)
        if path == "/api/runs":
            items = _enumerate_runs(self.results_root)
            return self._json({"status": "ok", "runs": items})
        if path == "/api/run":
            run_id_list = query.get("id")
            if not run_id_list:
                return self._json({"status": "missing_run_id"}, 400)
            run_id = urllib.parse.unquote(run_id_list[0])
            if ".." in run_id or "/" in run_id:
                return self._json({"status": "invalid_run_id"}, 400)
            try:
                run_root = _safe_run_root(self.results_root, run_id)
            except ValueError:
                return self._json({"status": "invalid_run_id"}, 400)
            if not run_root.exists():
                return self._json({"status": "not_found"}, 404)
            return self._json({"status": "ok", "run": _load_run_payload(self.results_root, run_root)})
        if path.startswith("/api/live/"):
            run_id = urllib.parse.unquote(path.removeprefix("/api/live/"))
            if not run_id or ".." in run_id or "/" in run_id:
                return self._json({"status": "invalid_run_id"}, 400)
            try:
                run_root = _safe_run_root(self.results_root, run_id)
            except ValueError:
                return self._json({"status": "invalid_run_id"}, 400)
            if not run_root.exists():
                return self._json({"status": "not_found"}, 404)
            run_payload = _load_run_payload(self.results_root, run_root)
            pane_id = str(run_payload.get("dmux_council", {}).get("pane_id", "")).strip()
            capture = _run_tmux_capture(pane_id)
            return self._json(
                {
                    "status": "ok",
                    "run_id": run_id,
                    "dmux_status": run_payload.get("dmux_council", {}).get("dispatch_status", ""),
                    "dmux_wait_status": run_payload.get("dmux_council", {}).get("council_wait_status", ""),
                    "pane_id": pane_id,
                    "capture": capture,
                    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            )
        if path == "/api/council-replay":
            from council_replay import build_council_replay
            last_n = int(query.get("last", ["20"])[0])
            replay = build_council_replay(self.results_root, last_n=min(last_n, 50))
            return self._json(replay)
        if path == "/api/leaderboard":
            from leaderboard import get_leaderboard
            suite_filter = (query.get("suite", [""])[0]).strip()
            category_filter = (query.get("category", [""])[0]).strip()
            lb = get_leaderboard(
                _enumerate_runs,
                self.results_root,
                suite=suite_filter,
                category=category_filter,
            )
            lb["status"] = "ok"
            return self._json(lb)
        if path == "/api/benchmarks":
            from benchmark_registry import list_benchmarks
            benchmarks = list_benchmarks()
            return self._json({"status": "ok", "benchmarks": benchmarks})
        if path == "/api/datasets":
            from dataset_manager import list_datasets
            datasets = list_datasets(self.results_root)
            return self._json({"status": "ok", "datasets": datasets})
        if path == "/api/analysis/pareto":
            from quality_analysis import get_pareto_data
            category = (query.get("category", [""])[0]).strip()
            pareto = get_pareto_data(_enumerate_runs(self.results_root), results_root=self.results_root, category=category)
            pareto["status"] = "ok"
            return self._json(pareto)
        if path == "/api/analysis/regression":
            from quality_analysis import detect_regression
            current_id = (query.get("current", [""])[0]).strip()
            baseline_id = (query.get("baseline", [""])[0]).strip()
            try:
                threshold = float(query.get("threshold", ["0.02"])[0])
            except ValueError:
                return self._json({"status": "invalid_threshold", "error": "threshold must be a number"}, 400)
            if not current_id or not baseline_id:
                return self._json({"status": "missing_params", "error": "current and baseline required"}, 400)
            runs = _enumerate_runs(self.results_root)
            current_runs = [r for r in runs if r.get("run_id") == current_id]
            baseline_runs = [r for r in runs if r.get("run_id") == baseline_id]
            if not current_runs:
                return self._json({"status": "not_found", "error": "current run not found"}, 404)
            if not baseline_runs:
                return self._json({"status": "not_found", "error": "baseline run not found"}, 404)
            result = detect_regression(current_runs, baseline_runs, threshold=threshold)
            result["status"] = "ok"
            return self._json(result)
        if path == "/api/custom-evals":
            from custom_eval import list_evals
            return self._json({"status": "ok", "evals": list_evals()})

        if path.startswith("/api/custom-evals/") and path.endswith("/results"):
            eval_id = path.removeprefix("/api/custom-evals/").removesuffix("/results")
            if not eval_id or ".." in eval_id:
                return self._json({"status": "invalid_id"}, 400)
            from custom_eval import get_eval_results
            return self._json({"status": "ok", "results": get_eval_results(eval_id)})

        if path.startswith("/api/custom-evals/"):
            eval_id = path.removeprefix("/api/custom-evals/")
            if not eval_id or ".." in eval_id:
                return self._json({"status": "invalid_id"}, 400)
            from custom_eval import get_eval
            spec = get_eval(eval_id)
            if not spec:
                return self._json({"status": "not_found"}, 404)
            return self._json({"status": "ok", "eval": spec})

        if path == "/api/playground/sessions":
            from prompt_playground import list_sessions
            return self._json({"status": "ok", "sessions": list_sessions()})

        if path.startswith("/api/playground/session"):
            qs = urllib.parse.parse_qs(parsed.query)
            session_id = qs.get("id", [""])[0]
            if not session_id:
                return self._json({"status": "missing_id"}, 400)
            from prompt_playground import get_session
            session = get_session(session_id)
            if not session:
                return self._json({"status": "not_found"}, 404)
            return self._json({"status": "ok", "session": session})

        if path == "/api/latency":
            qs = urllib.parse.parse_qs(parsed.query)
            model = qs.get("model", [None])[0]
            from latency_tracker import get_stats
            return self._json({"status": "ok", "stats": get_stats(model)})

        if path == "/api/monitor/summary":
            from monitor import get_monitor_summary
            return self._json({"status": "ok", **get_monitor_summary()})

        if path == "/api/monitor/alerts":
            from monitor import get_alerts
            return self._json({"status": "ok", "alerts": get_alerts()})

        if path == "/api/monitor/rolling":
            qs = urllib.parse.parse_qs(parsed.query)
            model = qs.get("model", [None])[0]
            metric = qs.get("metric", [None])[0]
            from monitor import get_rolling_averages
            return self._json({"status": "ok", "averages": get_rolling_averages(model, metric)})

        return self.send_error(404)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        
        if path == "/api/run/start":
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length == 0:
                return self._json({"status": "missing_body"}, 400)
                
            try:
                body = self.rfile.read(content_length).decode("utf-8")
                payload = json.loads(body)
            except (json.JSONDecodeError, UnicodeDecodeError):
                return self._json({"status": "invalid_json"}, 400)
                
            run_id = payload.get("run_id")
            model = payload.get("model", "o3-mini")
            workers = str(payload.get("workers", "8"))
            benchmark_key = payload.get("benchmark_key", "swe_rebench")

            if not run_id:
                return self._json({"status": "missing_run_id"}, 400)
                
            if ".." in run_id or "/" in run_id:
                return self._json({"status": "invalid_run_id"}, 400)
                
            try:
                run_root = _safe_run_root(self.results_root, run_id)
            except ValueError:
                return self._json({"status": "invalid_run_id"}, 400)
                
            if run_root.exists():
                return self._json({"status": "run_already_exists"}, 409)
                
            # Launch the run in the background
            script_path = Path(__file__).parent / "run_rebench_v2_autonomous.py"
            cmd = [
                "python3",
                str(script_path),
                "--run-id", run_id,
                "--model", model,
                "--workers", workers,
                "--results-root", str(self.results_root),
                "--dmux-council-mode", "auto",
                "--dmux-max-top"
            ]
            
            try:
                subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True
                )
                return self._json({"status": "ok", "run_id": run_id})
            except Exception as e:
                return self._json({"status": "launch_failed", "error": str(e)}, 500)

        if path == "/api/analysis/quality-gate":
            from quality_analysis import quality_gate
            from leaderboard import build_leaderboard
            content_length = int(self.headers.get("Content-Length", 0))
            config = {}
            if content_length > 0:
                try:
                    body = self.rfile.read(content_length).decode("utf-8")
                    config = json.loads(body)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass
            runs = _enumerate_runs(self.results_root)
            lb = build_leaderboard(runs, results_root=self.results_root)
            entries = lb.get("entries", [])
            result = quality_gate(entries, config)
            result["status"] = "ok"
            return self._json(result)

        if path == "/api/custom-evals":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                spec_dict = json.loads(body)
            except json.JSONDecodeError:
                return self._json({"status": "invalid_json"}, 400)
            from custom_eval import create_eval
            result = create_eval(spec_dict)
            return self._json({"status": "ok", "eval": result}, 201)

        if path.startswith("/api/custom-evals/") and path.endswith("/run"):
            eval_id = path.removeprefix("/api/custom-evals/").removesuffix("/run")
            if not eval_id or ".." in eval_id:
                return self._json({"status": "invalid_id"}, 400)
            content_length = int(self.headers.get("Content-Length", 0))
            config = {}
            if content_length > 0:
                try:
                    body = self.rfile.read(content_length).decode("utf-8")
                    config = json.loads(body)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass
            model = config.get("model", "claude-sonnet-4-20250514")
            from custom_eval import run_eval_suite
            result = run_eval_suite(eval_id, model, config)
            if "error" in result:
                return self._json({"status": result["error"]}, 404)
            return self._json({"status": "ok", "result": result})

        if path == "/api/playground/run":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                return self._json({"status": "invalid_json"}, 400)
            prompt = payload.get("prompt", "")
            models = payload.get("models", [])
            temperature = float(payload.get("temperature", 0.7))
            max_tokens = int(payload.get("max_tokens", 1024))
            if not prompt or not models:
                return self._json({"status": "missing_fields"}, 400)
            from prompt_playground import run_prompt, save_session
            results = run_prompt(prompt, models, temperature, max_tokens)
            # Record latency data
            from latency_tracker import record as lt_record
            for r in results:
                tps = r["tokens_out"] / (r["latency_ms"] / 1000) if r.get("latency_ms", 0) > 0 and r.get("tokens_out", 0) > 0 else 0
                lt_record(r["model"], r.get("ttft_ms", 0), tps, r.get("latency_ms", 0), r.get("tokens_in", 0), r.get("tokens_out", 0))
            session = save_session(prompt, results)
            return self._json({"status": "ok", "results": results, "session_id": session["session_id"]})

        if path == "/api/monitor/webhook":
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length).decode("utf-8")
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                return self._json({"status": "invalid_json"}, 400)
            from monitor import ingest_webhook
            result = ingest_webhook(payload)
            return self._json(result)

        self.send_error(404)

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        # DELETE /api/run/{run_id}
        if path.startswith("/api/run/"):
            run_id = urllib.parse.unquote(path.removeprefix("/api/run/"))
            if not run_id or ".." in run_id or "/" in run_id:
                return self._json({"status": "invalid_run_id"}, 400)
            try:
                run_root = _safe_run_root(self.results_root, run_id)
            except ValueError:
                return self._json({"status": "invalid_run_id"}, 400)
            if not run_root.exists():
                return self._json({"status": "not_found"}, 404)
            # Move to trash directory
            trash_root = self.results_root / ".trash"
            trash_root.mkdir(parents=True, exist_ok=True)
            trash_dest = trash_root / run_id
            if trash_dest.exists():
                shutil.rmtree(trash_dest)
            shutil.move(str(run_root), str(trash_dest))
            return self._json({"status": "ok", "run_id": run_id})

        if path.startswith("/api/custom-evals/"):
            eval_id = path.removeprefix("/api/custom-evals/")
            if not eval_id or ".." in eval_id:
                return self._json({"status": "invalid_id"}, 400)
            from custom_eval import delete_eval
            if delete_eval(eval_id):
                return self._json({"status": "ok"})
            return self._json({"status": "not_found"}, 404)

        self.send_error(404)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-root", default=str(DEFAULT_RESULTS_ROOT), help="Directory with rebench run folders.")
    parser.add_argument("--port", type=int, default=8765, help="HTTP port for the dashboard.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host.")
    parser.add_argument("--run-id", default="", help="Optional run id to auto-select on load.")
    parser.add_argument("--open", action="store_true", help="Open dashboard in default browser on startup.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    results_root = Path(args.results_root).expanduser().resolve()
    results_root.mkdir(parents=True, exist_ok=True)
    assets_root = (Path(__file__).parent.parent / "ui").resolve()
    RebenchDashboardHandler.results_root = results_root
    RebenchDashboardHandler.assets_root = assets_root
    run_id = (str(args.run_id).strip())
    if run_id:
        run_id = urllib.parse.quote(run_id, safe="")

    server = ThreadingHTTPServer((args.host, int(args.port)), RebenchDashboardHandler)
    url = f"http://{args.host}:{args.port}/"
    if run_id:
        url = f"{url}?run={run_id}"
    if args.open:
        try:
            import webbrowser

            webbrowser.open(url)
        except Exception:
            pass
    print(f"Serving REbench Council Dashboard at {url}")

    # Run and display deploy readiness checks
    deploy_status = check_deploy_status(results_root)
    print_deploy_status(deploy_status)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
