# Rebench Council Dashboard

Start a standalone web dashboard for SWE-rebench council runs.

1. Produce runs with the autonomous loop:
   - `python3 scripts/bench/run_rebench_v2_autonomous.py ...`
2. Launch dashboard:
   - `python3 scripts/bench/rebench_ui_server.py --results-root results --open`
3. Open in browser:
   - `http://127.0.0.1:8765/`

What you get:

- live run inventory and metadata
- council focus buckets and packet previews
- ranked tweaks from `council_plan.json` in agent-friendly cards
- live dmux pane feed with marker detection (`DMUX_COUNCIL_DONE`)
- provider-branded run badges

Endpoint notes:

- `/api/runs` returns discovered runs
- `/api/run?id=<run_id>` returns detailed payload
- `/api/live/<run_id>` polls tmux capture excerpt for live council stream

One-click launcher:

- Run from repo root:
  - `./run-improve.sh`
- The launcher will:
  - prompt for run id/model/workers
  - run the agent-improvement harness
  - automatically open the dashboard (default) with the run selected
- Legacy launcher (kept for Finder workflow):
  - `./run_improvement_harness.command`
- Optional icon asset:
  - [improvement_harness_logo.svg](/Users/tikka/Documents/Cursor/imaginethat-cli/scripts/bench/rebench_ui/improvement_harness_logo.svg)
  - Use it as the Finder custom icon for `run_improvement_harness.command`.
