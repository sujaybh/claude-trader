#!/usr/bin/env bash
set -e

# Docker creates named volume mount points as root:root.
# Fix ownership before appuser tries to write auth tokens / session data there.
chown -R appuser:appuser /home/appuser/.claude 2>/dev/null || true

echo "Starting investor-claude container"
echo "LLM endpoint: ${LLM_HOST}:${LLM_PORT} (${LLM_MODEL})"
echo "Paper trading: ${PAPER_TRADING:-true}"
echo ""
echo "Attach:  docker exec -it -u appuser investor-claude tmux attach -t claude"
echo "Detach:  Ctrl-b then d"
echo ""

# Launch Claude Code in a tmux session as appuser (inherits compose env vars)
su -s /bin/bash appuser -c \
    "cd /app && tmux new-session -d -s claude 'claude --dangerously-skip-permissions'"

# Keep container alive; if a TTY is attached drop straight into the session
if [ -t 0 ]; then
    exec su -s /bin/bash appuser -c "tmux attach -t claude"
else
    tail -f /dev/null
fi
