#!/bin/bash
set -e

echo "======================================"
echo "  Agent Improvement Studio (Docker)   "
echo "======================================"

# Check if .env exists, if not prompt for keys
if [ ! -f .env ]; then
    echo "First time setup! Let's configure your environment."
    read -p "Enter your OPENAI_API_KEY (optional, press enter to skip): " openai_key
    read -p "Enter your ANTHROPIC_API_KEY (optional, press enter to skip): " anthropic_key
    
    echo "OPENAI_API_KEY=$openai_key" > .env
    echo "ANTHROPIC_API_KEY=$anthropic_key" >> .env
    echo "Saved to .env"
fi

# Ensure the dummy target directory exists
mkdir -p my-agent-code

echo "Building and starting Docker container..."
docker-compose up -d --build

echo "======================================"
echo "Studio is running!"
echo "Open your browser to: http://localhost:8765"
echo "To stop: docker-compose down"
echo "======================================"

# Try to open browser
if command -v open &> /dev/null; then
    open http://localhost:8765
elif command -v xdg-open &> /dev/null; then
    xdg-open http://localhost:8765
fi
