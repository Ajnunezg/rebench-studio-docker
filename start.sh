#!/bin/bash
set -e

# Ensure results directory exists
mkdir -p /app/results

# Run optional install command for the target codebase
if [ -n "$INSTALL_CMD" ]; then
    echo "Running install command..."
    (cd /app/target && bash -c "$INSTALL_CMD")
fi

# Initialize headless tmux layout if requested
if [ "$USE_DMUX" = "true" ]; then
    echo "Initializing headless dmux session..."
    cd /app/backend
    DMUX_MAX_NO_ATTACH=1 ./dmux_max_layout.sh
    cd /app
fi

echo "Starting Rebench UI Server..."
exec python3 /app/backend/rebench_ui_server.py --results-root /app/results
