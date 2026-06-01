#!/usr/bin/env bash
# Wrapper for cron — runs one trading session (open or close) via Claude Code.
# Usage: run_session.sh open|close

SESSION="${1:-open}"
WORKDIR="/home/anomander/RandomProject/investor-claude"
LOGDIR="$WORKDIR/logs"
LOGFILE="$LOGDIR/session_$(date +%Y-%m-%d)_${SESSION}.log"

export PATH="/home/anomander/.local/bin:/home/anomander/anaconda3/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
export HOME="/home/anomander"

mkdir -p "$LOGDIR"
cd "$WORKDIR"

echo "=== $(date) | SESSION=$SESSION ===" | tee -a "$LOGFILE"

/home/anomander/.local/bin/claude \
  --print \
  --dangerously-skip-permissions \
  --verbose \
  --output-format stream-json \
  "read @CLAUDE.md and @CLAUDE_TRADER.md and execute the pipeline with all the semiconductor stocks" \
  2>&1 | python3 -u -c "
import sys, json
for line in sys.stdin:
    line = line.rstrip()
    if not line:
        continue
    try:
        obj = json.loads(line)
        # Print text from assistant messages in real time
        for block in obj.get('message', {}).get('content', []):
            if block.get('type') == 'text' and block.get('text','').strip():
                print(block['text'], end='', flush=True)
    except Exception:
        # Non-JSON lines (e.g. errors) pass through as-is
        print(line, flush=True)
" | tee -a "$LOGFILE"

echo "" | tee -a "$LOGFILE"
echo "=== DONE $(date) ===" | tee -a "$LOGFILE"
