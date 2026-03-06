# Scheduling Automated Runs

Rebench Studio includes a built-in scheduler that can automatically launch evaluation runs on a cron-like schedule. No external dependencies are required -- the cron parser is pure Python.

## Cron Expression Syntax

Schedules use standard five-field cron expressions:

```
minute  hour  day-of-month  month  day-of-week
  0      22       *           *        *
```

| Field         | Range   | Special characters |
|---------------|---------|-------------------|
| Minute        | 0-59    | `*` `,` `-` `/`   |
| Hour          | 0-23    | `*` `,` `-` `/`   |
| Day of month  | 1-31    | `*` `,` `-` `/`   |
| Month         | 1-12    | `*` `,` `-` `/` + names (jan-dec) |
| Day of week   | 0-6     | `*` `,` `-` `/` + names (sun-sat) |

Day of week: 0 = Sunday, 1 = Monday, ..., 6 = Saturday.

### Supported operators

- `*` -- every valid value
- `*/n` -- every n-th value (e.g. `*/15` in the minute field = every 15 minutes)
- `n-m` -- range from n to m inclusive
- `n-m/s` -- range with step
- `n,m` -- list of specific values
- Three-letter names for months (`jan`, `feb`, ...) and days (`sun`, `mon`, ...)

## Common Examples

| Pattern           | Cron expression    |
|-------------------|--------------------|
| Every hour        | `0 * * * *`        |
| Daily at 10 PM    | `0 22 * * *`       |
| Daily at 6 AM     | `0 6 * * *`        |
| Weekly on Monday  | `0 22 * * 1`       |
| First of month    | `0 0 1 * *`        |
| Every 30 minutes  | `*/30 * * * *`     |
| Weekdays at 9 AM  | `0 9 * * 1-5`      |
| Twice daily       | `0 6,18 * * *`     |

## Managing Schedules

### Via the UI

1. Click the **Schedules** button in the toolbar (or press `s`).
2. View existing schedules with their next-run time and enable/disable toggles.
3. Click **+ New Schedule** to open the creation form.
4. Choose a cron preset or type a custom expression.
5. Select agent type, model, and worker count.
6. Click **Create Schedule**.

Each schedule card shows:
- The cron expression and run parameters
- Next scheduled run time
- Last run time
- Enable/disable toggle
- Manual trigger and delete buttons

### Via the API

```bash
# List schedules
curl http://localhost:8765/api/schedules

# Create a schedule
curl -X POST http://localhost:8765/api/schedules \
  -H "Content-Type: application/json" \
  -d '{"name":"nightly-kira","agent":"kira","model":"claude-opus-4-6","workers":8,"cron":"0 22 * * *"}'

# Update a schedule (enable/disable, change cron, etc.)
curl -X PUT http://localhost:8765/api/schedules/<id> \
  -H "Content-Type: application/json" \
  -d '{"enabled":false}'

# Delete a schedule
curl -X DELETE http://localhost:8765/api/schedules/<id>

# Manually trigger a schedule
curl -X POST http://localhost:8765/api/schedules/<id>/trigger \
  -H "Content-Type: application/json" \
  -d '{}'
```

## Monitoring Scheduled Runs

- Scheduled runs appear in the main run list like any other run, with IDs prefixed `sched-` (e.g. `sched-nightly-kira-20260305-220000`).
- Manually triggered runs are prefixed `manual-`.
- Each schedule's **Last run** timestamp updates after each trigger.
- Check the server logs for `rebench-scheduler` log entries to diagnose timing issues.

## How It Works

1. The scheduler runs as a daemon thread inside the server process.
2. Every 60 seconds it checks all enabled schedules.
3. If the current time is at or past a schedule's `next_run`, it fires.
4. Firing creates a new run directory and launches the agent subprocess via the internal `ProcessTracker`, identical to the "Start Run" button.
5. After firing, `last_run` and `next_run` are updated and persisted to `results/.schedules.json`.

## Persistence

Schedules are stored in `results/.schedules.json`. This file is automatically created and updated. It is safe to manually edit while the server is stopped, but do not edit it while the server is running.

## Limitations and Caveats

- **Resolution**: The scheduler checks every 60 seconds. A schedule might fire up to 60 seconds late.
- **No missed-run recovery**: If the server is down when a schedule is due, that run is skipped. The next check will fire immediately if the time has passed, creating one run (not backfilling missed ones).
- **Single server**: The scheduler runs in-process. There is no distributed locking -- do not run multiple server instances pointing at the same results directory.
- **Timezone**: All schedule times are evaluated in UTC.
- **No second-level precision**: The minimum resolution is one minute.
- **Run ID uniqueness**: Scheduled run IDs include timestamps to avoid collisions, but rapid re-triggering (within the same second) could conflict.
