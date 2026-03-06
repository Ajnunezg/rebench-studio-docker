# CI/CD Integration Guide

This document covers how to set up, configure, and use the GitHub Actions
workflows for Rebench Studio Docker.

## Table of Contents

- [Overview](#overview)
- [Workflows](#workflows)
- [Setting Up GitHub Actions](#setting-up-github-actions)
- [Required Secrets](#required-secrets)
- [Build and Test Workflow](#build-and-test-workflow)
- [Benchmark Workflow](#benchmark-workflow)
- [Customizing Benchmark Triggers](#customizing-benchmark-triggers)
- [Interpreting CI Results](#interpreting-ci-results)
- [Setting Regression Thresholds](#setting-regression-thresholds)
- [Troubleshooting](#troubleshooting)

---

## Overview

Rebench Studio Docker ships with two GitHub Actions workflows:

1. **Build & Test** (`docker-build-test.yml`) -- runs on every push and PR to
   verify the Docker image builds, the container starts, and the API responds.
2. **Rebench Benchmark** (`rebench-benchmark.yml`) -- runs benchmarks on
   demand, on a schedule, or when a PR is labeled. Results are uploaded as
   artifacts and optionally posted as a PR comment.

Both workflows rely on helper scripts in the `scripts/` directory:

| Script | Purpose |
|--------|---------|
| `scripts/ci-health-check.sh` | Polls the `/health` endpoint until the server is ready |
| `scripts/run-benchmark-ci.sh` | Starts a benchmark run, polls for completion, and validates results |

---

## Setting Up GitHub Actions

### Prerequisites

1. Your repository must be hosted on GitHub.
2. The `/health` API endpoint must be available on the server (added in Week 2).
3. GitHub Actions must be enabled for the repository (Settings > Actions >
   General).

### Quick Start

1. Push the workflow files to your repository:

   ```
   .github/workflows/docker-build-test.yml
   .github/workflows/rebench-benchmark.yml
   scripts/ci-health-check.sh
   scripts/run-benchmark-ci.sh
   ```

2. Configure the required secrets (see below).

3. Push to `master` or open a pull request -- the Build & Test workflow will
   run automatically.

4. To run a benchmark, use the manual dispatch from the Actions tab or add the
   `run-benchmark` label to a PR.

---

## Required Secrets

Navigate to your repository's **Settings > Secrets and variables > Actions**
and add the following secrets:

| Secret | Required | Description |
|--------|----------|-------------|
| `OPENAI_API_KEY` | For OpenAI models | API key for GPT/o1/o3 model access |
| `ANTHROPIC_API_KEY` | For Anthropic models | API key for Claude model access |

Both keys are passed to the Docker container as environment variables. If you
only benchmark one provider's models, you only need that provider's key.

**Important**: Never commit API keys to your repository. Always use GitHub
Secrets.

### Optional Secrets

| Secret | Description |
|--------|-------------|
| `SLACK_WEBHOOK_URL` | Post benchmark results to a Slack channel |
| `CUSTOM_RESULTS_BUCKET` | S3/GCS bucket for long-term result storage |

---

## Build and Test Workflow

**File**: `.github/workflows/docker-build-test.yml`

**Triggers**: Every push and pull request to `master` / `main`.

### What It Does

1. Checks out the repository.
2. Builds the Docker image (`docker build -t rebench:test .`).
3. Starts the container via `docker compose up -d`.
4. Runs `scripts/ci-health-check.sh` to wait for the server to become healthy
   (polls `/health` every 2 seconds, up to 60 seconds).
5. Tests the API endpoints:
   - `GET /health` -- confirms the health endpoint responds.
   - `GET /api/runs` -- confirms the runs API returns valid JSON with
     `status: "ok"`.
   - `GET /` -- confirms static file serving works.
6. Tears down the container (always, even on failure).

### Typical Run Time

2-5 minutes, depending on Docker layer caching.

### Customization

To add additional endpoint tests, edit the "Test API endpoints" step. For
example, to test a specific run:

```yaml
- name: Test specific run endpoint
  run: |
    curl -fsS "http://localhost:8765/api/run?id=test-run" || echo "Expected 404 for non-existent run"
```

---

## Benchmark Workflow

**File**: `.github/workflows/rebench-benchmark.yml`

**Triggers**:
- Manual dispatch (Actions tab > "Rebench Benchmark" > "Run workflow")
- Nightly schedule (02:00 UTC, Monday-Friday)
- Pull request with the `run-benchmark` label

### Inputs

| Input | Default | Description |
|-------|---------|-------------|
| `model` | `o3-mini` | The model to benchmark |
| `suite` | `default` | Benchmark suite name |
| `workers` | `8` | Number of parallel workers |
| `min_pass_rate` | `0` | Minimum acceptable pass rate (0-100) |
| `timeout` | `3600` | Maximum seconds to wait for completion |

### What It Does

1. Builds the Docker image and starts the container.
2. Waits for the server to become healthy.
3. Runs `scripts/run-benchmark-ci.sh` with the specified parameters.
4. Uploads the `benchmark-results/` directory as a GitHub Actions artifact
   (retained for 90 days).
5. If triggered from a PR, posts a formatted Markdown comment with the
   results table.
6. Tears down the container.

### Manual Dispatch

1. Go to the **Actions** tab in your repository.
2. Select **Rebench Benchmark** from the left sidebar.
3. Click **Run workflow**.
4. Fill in the parameters:
   - **Model**: e.g., `o3-mini`, `claude-sonnet-4-20250514`, `gpt-4o`
   - **Suite**: the benchmark suite name
   - **Workers**: number of parallel evaluation workers
   - **Min pass rate**: set to `0` to disable threshold checking
   - **Timeout**: in seconds
5. Click **Run workflow**.

### Nightly Schedule

By default, benchmarks run at 02:00 UTC on weekdays. To change the schedule,
edit the `cron` expression in the workflow file:

```yaml
schedule:
  # Every day at midnight UTC
  - cron: "0 0 * * *"

  # Every Sunday at 06:00 UTC
  - cron: "0 6 * * 0"
```

See [crontab.guru](https://crontab.guru/) for help with cron expressions.

---

## Customizing Benchmark Triggers

### Trigger on PR Label

The benchmark workflow runs on PRs that have the `run-benchmark` label. To use
a different label:

```yaml
pull_request:
  types: [labeled]
# ...
if: >-
  contains(github.event.pull_request.labels.*.name, 'your-label-name')
```

### Trigger on Comment

To trigger benchmarks from a PR comment (e.g., `/benchmark o3-mini`), you
would add an `issue_comment` trigger. This requires additional parsing logic
and is left as an exercise.

### Trigger After Build & Test

To run benchmarks only after a successful build:

```yaml
on:
  workflow_run:
    workflows: ["Build & Test"]
    types: [completed]
    branches: [master]
```

---

## Interpreting CI Results

### Build & Test

- **Green check**: The Docker image builds, the container starts, and all API
  endpoints respond correctly.
- **Red X**: Something failed. Check the logs:
  - Build failure: likely a Dockerfile or dependency issue.
  - Health check timeout: the server did not start within 60 seconds.
  - API test failure: an endpoint returned an unexpected response.

### Benchmark Results

The benchmark script generates several output files:

| File | Contents |
|------|----------|
| `benchmark-results/results.json` | Full API response with run details |
| `benchmark-results/summary.md` | Markdown summary table |
| `benchmark-results/benchmark.log` | Timestamped execution log |

The summary table includes:

| Metric | Description |
|--------|-------------|
| **Status** | Final run status (completed, failed, error, etc.) |
| **Total tasks** | Number of benchmark tasks evaluated |
| **Passed** | Tasks that resolved successfully |
| **Failed** | Tasks that did not resolve |
| **Pass rate** | Percentage of passed tasks |
| **Threshold** | Minimum pass rate configured for this run |

### PR Comments

When triggered from a PR, the workflow posts (or updates) a comment with the
results table. The comment is updated in-place on subsequent runs to avoid
cluttering the PR.

---

## Setting Regression Thresholds

### Per-Run Threshold

Set the `min_pass_rate` input when dispatching a workflow:

- **0** (default): No threshold checking. The run reports results but always
  passes (unless the run itself errors out).
- **1-100**: The benchmark exits with a non-zero code if the pass rate falls
  below this value, causing the workflow to fail.

### Recommended Strategy

1. **Establish a baseline**: Run the benchmark several times to determine your
   model's typical pass rate on the suite.
2. **Set a conservative threshold**: Use a threshold 5-10 percentage points
   below the baseline to catch significant regressions without failing on
   normal variance.
3. **Increase gradually**: As your agent improves, ratchet the threshold
   upward.

### Example Thresholds

| Model | Suite | Typical Pass Rate | Recommended Threshold |
|-------|-------|-------------------|-----------------------|
| o3-mini | default | ~45% | 35% |
| claude-sonnet | default | ~50% | 40% |
| gpt-4o | default | ~55% | 45% |

These are illustrative values. Your actual results will depend on your agent
code and the benchmark suite.

### Nightly Regression Detection

For nightly runs, configure the threshold in the workflow schedule section.
Since `workflow_dispatch` inputs are not available for scheduled runs, you can
set defaults directly in the `env` block:

```yaml
env:
  MODEL: ${{ inputs.model || 'o3-mini' }}
  MIN_PASS_RATE: ${{ inputs.min_pass_rate || '35' }}
```

Change the fallback value (`'35'` in this example) to your desired nightly
threshold.

---

## Troubleshooting

### Health check times out

The server has 60 seconds to start. If it consistently times out:

1. Check the container logs: `docker compose logs`
2. Verify the Dockerfile builds successfully: `docker build -t rebench:test .`
3. Ensure port 8765 is not already in use.
4. Try increasing the timeout: edit `ci-health-check.sh` or pass a longer
   timeout as the second argument.

### Benchmark never completes

The default timeout is 3600 seconds (1 hour). If benchmarks routinely time out:

1. Reduce the number of tasks in the suite.
2. Increase the `--timeout` value.
3. Check that the model API key is valid and has sufficient quota.

### API key errors

If you see authentication errors in the container logs:

1. Verify the secrets are set in **Settings > Secrets and variables > Actions**.
2. Ensure the secret names match exactly: `OPENAI_API_KEY`,
   `ANTHROPIC_API_KEY`.
3. Check that the keys are not expired or rate-limited.

### Docker build fails in CI

- Ensure the Dockerfile does not reference files outside the build context.
- Check that all `COPY` source paths exist relative to the repository root.
- If using a `.dockerignore`, verify it does not exclude required files.

### PR comment not posting

The workflow needs `pull-requests: write` permission. This is set in the
workflow file but may be overridden by repository or organization settings:

1. Check **Settings > Actions > General > Workflow permissions**.
2. Ensure "Read and write permissions" is selected, or that the specific
   permission is granted.
