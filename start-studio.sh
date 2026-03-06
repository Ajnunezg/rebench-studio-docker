#!/bin/bash
set -e

REBENCH_PORT="${REBENCH_PORT:-8765}"
APP_URL="http://localhost:${REBENCH_PORT}"

echo "======================================"
echo "  Agent Improvement Studio (Docker)   "
echo "======================================"

# Ensure .env file exists, but never overwrite an existing one.
# Carry over any shell environment vars that are already set.
ensure_env_file() {
    if [ -f .env ]; then
        echo "Using existing .env file."
        return
    fi
    echo "Creating .env file..."
    {
        echo "OPENAI_API_KEY=${OPENAI_API_KEY:-}"
        echo "ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}"
        echo "REBENCH_PORT=${REBENCH_PORT}"
    } > .env

    # If keys were not in environment, prompt interactively
    if [ -z "${OPENAI_API_KEY:-}" ] && [ -z "${ANTHROPIC_API_KEY:-}" ]; then
        echo "No API keys found in environment. Let's configure them."
        read -p "Enter your OPENAI_API_KEY (optional, press enter to skip): " openai_key
        read -p "Enter your ANTHROPIC_API_KEY (optional, press enter to skip): " anthropic_key
        {
            echo "OPENAI_API_KEY=${openai_key}"
            echo "ANTHROPIC_API_KEY=${anthropic_key}"
            echo "REBENCH_PORT=${REBENCH_PORT}"
        } > .env
    fi
    echo "Saved to .env"
}

ensure_env_file

# Ensure the dummy target directory exists
mkdir -p my-agent-code

echo "Building and starting Docker container..."
docker-compose up -d --build

echo "======================================"
echo "Studio is running!"
echo "Open your browser to: ${APP_URL}"
echo "To stop: docker-compose down"
echo "======================================"

# Try to open browser
if command -v open &> /dev/null; then
    open "${APP_URL}"
elif command -v xdg-open &> /dev/null; then
    xdg-open "${APP_URL}"
fi
