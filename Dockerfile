FROM python:3.11-slim

# Install system dependencies including tmux for dmux dispatch
RUN apt-get update && apt-get install -y \
    tmux \
    curl \
    git \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy the backend code and UI assets
COPY src/backend /app/backend
COPY src/ui /app/ui

# Set up environment variables
ENV PYTHONUNBUFFERED=1
ENV ITX_RESULTS_ROOT=/app/results
ENV PYTHONPATH=/app

# Expose the UI server port
EXPOSE 8765

# Start script
COPY start.sh /app/start.sh
RUN chmod +x /app/start.sh

CMD ["/app/start.sh"]
