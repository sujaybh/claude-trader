FROM node:22-bookworm-slim

RUN apt-get update && apt-get install -y \
    python3 python3-pip python3-venv \
    tmux curl git procps \
    && rm -rf /var/lib/apt/calls/*

RUN npm install -g @anthropic-ai/claude-code

# Non-root user for running Claude Code (--dangerously-skip-permissions refuses root)
RUN useradd -m -s /bin/bash appuser

WORKDIR /app

# Install Python deps as appuser
USER appuser
COPY --chown=appuser:appuser requirements.txt .
RUN python3 -m venv /home/appuser/.venv && \
    /home/appuser/.venv/bin/pip install --no-cache-dir -r requirements.txt

ENV PATH="/home/appuser/.venv/bin:$PATH"

COPY --chown=appuser:appuser . .
RUN mkdir -p /app/journal/logs

# Switch back to root so the entrypoint can fix Docker volume ownership before
# dropping to appuser. Named volumes are created as root:root by the daemon.
USER root
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
