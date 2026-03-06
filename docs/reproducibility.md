# Reproducibility Guide

Rebench Studio captures environment snapshots and supports seed management so
that benchmark runs can be reproduced as closely as possible.

## How to reproduce a run exactly

1. **Retrieve the environment snapshot** for the run you want to reproduce:

   ```
   GET /api/run/{run_id}/snapshot
   ```

   The response contains the full environment fingerprint: Python version,
   platform details, installed packages, git commits, and exposed environment
   variable names.

2. **Pin the same software versions.** Use the `packages` list from the
   snapshot to create a `requirements.txt` (or `pip freeze` file) and install
   it in your environment:

   ```bash
   pip install -r requirements.txt
   ```

3. **Check out the same code.** The snapshot records `agent_commit` (the
   HEAD of `/app/target`) and `rebench_commit` (the HEAD of the Rebench Studio
   repo). Use `git checkout <sha>` in each repository to match.

4. **Re-use the same seed.** If the original run was started with `--seed`,
   pass the same value:

   ```bash
   python run_rebench_v2_autonomous.py --seed 42 --model <model> ...
   ```

5. **Match environment variables.** The snapshot lists all non-internal env
   var names. Ensure the same API keys, provider URLs, and feature flags are
   set.

## Understanding the environment snapshot

Each run writes an `environment_snapshot.json` file into its run root
directory. The file contains:

| Field | Description |
|---|---|
| `captured_at` | UTC timestamp when the snapshot was taken |
| `timezone` | Local timezone names at capture time |
| `python.version` | Full Python version string |
| `python.executable` | Path to the Python binary |
| `platform.system` | OS name (Linux, Darwin, etc.) |
| `platform.release` | OS kernel release |
| `platform.machine` | CPU architecture (x86_64, arm64, etc.) |
| `platform.processor` | Processor description |
| `packages` | List of `{name, version}` from `pip freeze --local` |
| `agent_commit` | Git SHA of the agent code (`/app/target`) |
| `rebench_commit` | Git SHA of the Rebench Studio repository |
| `rebench_version` | Rebench Studio version string |
| `docker_image` | Container hostname (useful for Docker deployments) |
| `env_vars` | Sorted list of environment variable names (values omitted for security) |

## Seed management guide

The `--seed` flag on `run_rebench_v2_autonomous.py` controls Python's random
number generator via `random.seed()`. When a seed is provided:

- Task ordering becomes deterministic for the same input set.
- The seed value is saved in the run summary (`rebench_v2_autonomous_summary.json`)
  under the `"seed"` key.
- The seed is logged at startup for auditability.

**Usage:**

```bash
# Run with a fixed seed
python run_rebench_v2_autonomous.py --seed 42 --model o3-mini ...

# Run without a seed (default, non-deterministic ordering)
python run_rebench_v2_autonomous.py --model o3-mini ...
```

If `--seed` is not provided, the value is `null` in the summary, and Python
uses its default (OS-based) randomness source.

## Version pinning best practices

1. **Always use Docker images with a specific tag**, not `latest`. The
   `docker_image` field in the snapshot helps you trace back to the exact
   image used.

2. **Pin Python packages.** Run `pip freeze > requirements.txt` inside the
   container before starting benchmark runs. The snapshot captures the same
   information automatically, but having an explicit lockfile makes
   rebuilding easier.

3. **Tag your agent code.** Before each benchmark run, create a git tag
   or note the commit SHA. The snapshot records `agent_commit` but only
   if the `/app/target` directory is a git repository.

4. **Record the Rebench Studio version.** The `rebench_version` field
   provides a coarse version, but the `rebench_commit` SHA is more
   precise for tracking exactly which orchestration code was used.

## Comparing environments between runs

Use the snapshot diff endpoint to identify differences between two runs:

```
GET /api/runs/{run_id_a}/diff/{run_id_b}/snapshot
```

The response contains:

| Field | Description |
|---|---|
| `diffs` | Object with keys for each category that differs |
| `diffs.python_version` | Python version mismatch (`a` vs `b` values) |
| `diffs.platform` | Platform field mismatches |
| `diffs.packages` | Package version differences (added, removed, changed) |
| `diffs.agent_commit` | Agent code SHA mismatch |
| `identical` | Boolean, `true` when no differences were found |

**Example response:**

```json
{
  "status": "ok",
  "run_id_a": "run-20260301-001",
  "run_id_b": "run-20260302-001",
  "diffs": {
    "packages": {
      "anthropic": {"a": "0.49.0", "b": "0.50.1"},
      "requests": {"a": "2.31.0", "b": null}
    },
    "agent_commit": {
      "a": "abc1234...",
      "b": "def5678..."
    }
  },
  "identical": false
}
```

A `null` value for a package version means that package was not installed in
that run's environment. This makes it easy to spot added or removed
dependencies.
