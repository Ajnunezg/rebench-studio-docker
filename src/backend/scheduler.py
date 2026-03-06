"""File-based cron scheduler for automated Rebench runs.

Pure Python -- no external dependencies for cron parsing.
Schedules are persisted as JSON in ``results/.schedules.json``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger("rebench-scheduler")

# ---------------------------------------------------------------------------
# Cron expression parser
# ---------------------------------------------------------------------------

_MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_DOW_NAMES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}

_ALL_DOMS = set(range(1, 32))
_ALL_DOWS = set(range(0, 7))


def _parse_field(field: str, lo: int, hi: int, names: dict[str, int] | None = None) -> set[int]:
    """Parse a single cron field into a set of valid integer values.

    Supports: ``*``, ``*/step``, ``n``, ``n-m``, ``n-m/step``, comma lists,
    and three-letter name aliases for months / days-of-week.
    """
    if names:
        for name, val in names.items():
            field = re.sub(rf"\b{name}\b", str(val), field, flags=re.IGNORECASE)

    result: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue

        # */step  or  n-m/step
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = int(step_s)

        if part == "*":
            result.update(range(lo, hi + 1, step))
        elif "-" in part:
            a, b = part.split("-", 1)
            result.update(range(int(a), int(b) + 1, step))
        else:
            result.add(int(part))

    # Clamp to valid range
    return {v for v in result if lo <= v <= hi}


def _is_wildcard(field_set: set[int], lo: int, hi: int) -> bool:
    """Return True if the field set matches all values in [lo, hi] (i.e. was '*')."""
    return field_set == set(range(lo, hi + 1))


class CronExpr:
    """Minimal five-field cron expression (minute hour dom month dow).

    Standard cron semantics: when both day-of-month and day-of-week are
    non-wildcard, a match occurs if EITHER condition is true (OR / union),
    not AND (intersection).
    """

    __slots__ = ("minutes", "hours", "doms", "months", "dows", "raw",
                 "_dom_is_wildcard", "_dow_is_wildcard")

    def __init__(self, expr: str) -> None:
        self.raw = expr.strip()
        parts = self.raw.split()
        if len(parts) != 5:
            raise ValueError(f"Cron expression must have 5 fields, got {len(parts)}: {self.raw!r}")

        self.minutes = _parse_field(parts[0], 0, 59)
        self.hours = _parse_field(parts[1], 0, 23)
        self.doms = _parse_field(parts[2], 1, 31)
        self.months = _parse_field(parts[3], 1, 12, _MONTH_NAMES)
        self.dows = _parse_field(parts[4], 0, 6, _DOW_NAMES)

        # Track whether DOM / DOW were originally wildcards
        self._dom_is_wildcard = _is_wildcard(self.doms, 1, 31)
        self._dow_is_wildcard = _is_wildcard(self.dows, 0, 6)

        if not (self.minutes and self.hours and self.doms and self.months and self.dows):
            raise ValueError(f"Cron expression produced empty field set: {self.raw!r}")

    def matches(self, dt: datetime) -> bool:
        """Return True if *dt* matches this cron expression.

        Standard cron semantics for DOM/DOW:
        - If both DOM and DOW are wildcards (*), match any day.
        - If only one is restricted, use that restriction.
        - If both are restricted, use OR (union): match if EITHER matches.
        """
        if dt.minute not in self.minutes:
            return False
        if dt.hour not in self.hours:
            return False
        if dt.month not in self.months:
            return False

        # Python weekday: Monday=0 .. Sunday=6  -> cron: Sunday=0 .. Saturday=6
        cron_dow = (dt.weekday() + 1) % 7

        # DOM/DOW logic: OR when both are non-wildcard
        if self._dom_is_wildcard and self._dow_is_wildcard:
            # Both wildcard -- any day matches
            return True
        elif self._dom_is_wildcard:
            # Only DOW is restricted
            return cron_dow in self.dows
        elif self._dow_is_wildcard:
            # Only DOM is restricted
            return dt.day in self.doms
        else:
            # Both restricted -- standard cron uses OR (union)
            return dt.day in self.doms or cron_dow in self.dows

    def next_run_after(self, dt: datetime) -> datetime:
        """Compute the next datetime (minute resolution) that matches, starting *after* dt."""
        # Walk forward minute-by-minute, capped at ~2 years to avoid infinite loops.
        candidate = dt.replace(second=0, microsecond=0)
        # Advance at least one minute
        candidate = datetime(
            candidate.year, candidate.month, candidate.day,
            candidate.hour, candidate.minute, tzinfo=timezone.utc,
        )
        candidate += timedelta(minutes=1)

        # Fast-forward: skip days that can't match (month/dow/dom).
        limit = 366 * 2 * 24 * 60  # ~2 years in minutes
        for _ in range(limit):
            if self.matches(candidate):
                return candidate
            # If month doesn't match, jump to start of next month
            if candidate.month not in self.months:
                if candidate.month == 12:
                    candidate = datetime(candidate.year + 1, 1, 1, tzinfo=timezone.utc)
                else:
                    candidate = datetime(candidate.year, candidate.month + 1, 1, tzinfo=timezone.utc)
                continue
            # If day doesn't match, jump to next day
            cron_dow = (candidate.weekday() + 1) % 7
            # Use same OR logic for fast-forward
            day_ok = True
            if self._dom_is_wildcard and self._dow_is_wildcard:
                day_ok = True
            elif self._dom_is_wildcard:
                day_ok = cron_dow in self.dows
            elif self._dow_is_wildcard:
                day_ok = candidate.day in self.doms
            else:
                day_ok = candidate.day in self.doms or cron_dow in self.dows

            if not day_ok:
                candidate = datetime(
                    candidate.year, candidate.month, candidate.day, tzinfo=timezone.utc,
                ) + timedelta(days=1)
                continue
            # If hour doesn't match, jump to next hour
            if candidate.hour not in self.hours:
                candidate += timedelta(hours=1)
                candidate = candidate.replace(minute=0)
                continue
            # Minute doesn't match -- advance one minute
            candidate += timedelta(minutes=1)

        raise RuntimeError(f"Could not find next run for cron expression: {self.raw!r}")


# ---------------------------------------------------------------------------
# Schedule store (JSON file)
# ---------------------------------------------------------------------------

class ScheduleStore:
    """Thread-safe CRUD backed by ``results/.schedules.json``."""

    def __init__(self, results_root: Path) -> None:
        self._path = results_root / ".schedules.json"
        self._lock = threading.Lock()

    # -- persistence helpers --

    def _load(self) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except (json.JSONDecodeError, OSError):
            pass
        return []

    def _save(self, schedules: list[dict[str, Any]]) -> None:
        parent = self._path.parent
        parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(schedules, f, indent=2, ensure_ascii=True)
                f.write("\n")
            os.replace(tmp, str(self._path))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- public API --

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._load()

    def get(self, schedule_id: str) -> dict[str, Any] | None:
        with self._lock:
            for s in self._load():
                if s.get("id") == schedule_id:
                    return s
        return None

    def create(self, name: str, agent: str, model: str, workers: int, cron: str) -> dict[str, Any]:
        # Validate cron upfront
        expr = CronExpr(cron)
        now = datetime.now(timezone.utc)
        schedule: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "name": name,
            "agent": agent,
            "model": model,
            "workers": workers,
            "cron": cron,
            "enabled": True,
            "last_run": None,
            "next_run": expr.next_run_after(now).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        with self._lock:
            schedules = self._load()
            schedules.append(schedule)
            self._save(schedules)
        return schedule

    def update(self, schedule_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            schedules = self._load()
            for s in schedules:
                if s.get("id") != schedule_id:
                    continue
                for key in ("name", "agent", "model", "workers", "cron", "enabled"):
                    if key in fields:
                        s[key] = fields[key]
                # Re-compute next_run if cron changed
                if "cron" in fields:
                    expr = CronExpr(s["cron"])
                    now = datetime.now(timezone.utc)
                    s["next_run"] = expr.next_run_after(now).strftime("%Y-%m-%dT%H:%M:%SZ")
                self._save(schedules)
                return s
        return None

    def delete(self, schedule_id: str) -> bool:
        with self._lock:
            schedules = self._load()
            new = [s for s in schedules if s.get("id") != schedule_id]
            if len(new) == len(schedules):
                return False
            self._save(new)
            return True

    def mark_triggered(self, schedule_id: str, now: datetime) -> None:
        """Update ``last_run`` and re-compute ``next_run`` after a trigger."""
        with self._lock:
            schedules = self._load()
            for s in schedules:
                if s.get("id") != schedule_id:
                    continue
                s["last_run"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
                try:
                    expr = CronExpr(s["cron"])
                    s["next_run"] = expr.next_run_after(now).strftime("%Y-%m-%dT%H:%M:%SZ")
                except Exception:
                    s["next_run"] = None
                self._save(schedules)
                return


# ---------------------------------------------------------------------------
# Scheduler daemon thread
# ---------------------------------------------------------------------------

# Type alias for the callback that actually starts a run.
TriggerFn = Callable[[str, str, str, int], None]
"""trigger_fn(run_id, agent, model, workers)"""


class SchedulerThread:
    """Background thread that checks schedules every 60s and triggers due runs.

    Parameters
    ----------
    store:
        The ``ScheduleStore`` used for CRUD.
    trigger_fn:
        A callable ``(run_id, agent, model, workers) -> None`` that starts a run
        internally (not via HTTP).
    """

    def __init__(self, store: ScheduleStore, trigger_fn: TriggerFn) -> None:
        self._store = store
        self._trigger_fn = trigger_fn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()
        logger.info("Scheduler thread started (60s check interval)")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception:
                logger.exception("Scheduler tick error")
            self._stop.wait(timeout=60)

    def _tick(self) -> None:
        now = datetime.now(timezone.utc)
        schedules = self._store.list()
        for sched in schedules:
            if not sched.get("enabled"):
                continue
            next_run_str = sched.get("next_run")
            if not next_run_str:
                continue
            try:
                next_run = datetime.fromisoformat(next_run_str.replace("Z", "+00:00"))
            except (ValueError, TypeError):
                continue
            if now >= next_run:
                self._fire(sched, now)

    def _fire(self, sched: dict[str, Any], now: datetime) -> None:
        sched_id = sched["id"]
        sched_name = sched.get("name", sched_id)
        agent = sched.get("agent", "default")
        model = sched.get("model", "o3-mini")
        workers = int(sched.get("workers", 8))
        ts = now.strftime("%Y%m%d-%H%M%S")
        run_id = f"sched-{sched_name}-{ts}"
        # Sanitise run_id: only allow [a-zA-Z0-9._-]
        run_id = re.sub(r"[^a-zA-Z0-9._-]", "-", run_id)[:128]
        if not run_id or not run_id[0].isalnum():
            run_id = "s" + run_id

        logger.info("Scheduler firing schedule %s -> run %s", sched_name, run_id)
        try:
            self._trigger_fn(run_id, agent, model, workers)
            self._store.mark_triggered(sched_id, now)
            logger.info("Scheduled run %s started successfully", run_id)
        except Exception:
            logger.exception("Failed to fire scheduled run %s", run_id)
            # Still mark triggered to avoid rapid retry loops
            self._store.mark_triggered(sched_id, now)
