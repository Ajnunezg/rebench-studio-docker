#!/bin/bash
set -e

# Ensure results directory exists
mkdir -p /app/results

# Initialize headless tmux layout if requested
if [ "$USE_DMUX" = "true" ]; then
    echo "Initializing headless dmux session..."
    cd /app/backend
    DMUX_MAX_NO_ATTACH=1 ./dmux_max_layout.sh
    cd /app
fi

echo "Starting Rebench UI Server..."
python3 /app/backend/rebench_ui_server.py --results-root /app/results
