from __future__ import annotations
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import pytz

ET = pytz.timezone("America/New_York")
log = logging.getLogger(__name__)

_LOG_DIR = Path(__file__).parent / "logs"


class JournalLogger:
    def __init__(self, log_dir: Path | None = None):
        self.log_dir = log_dir or _LOG_DIR
        self.log_dir.mkdir(parents=True, exist_ok=True)
        today = datetime.now(ET).strftime("%Y-%m-%d")
        self.path = self.log_dir / f"trades_{today}.jsonl"

    def log_event(self, event: str, data: dict | None = None) -> None:
        record = {
            "ts": datetime.now(ET).isoformat(),
            "event": event,
        }
        if data:
            record.update(data)
        line = json.dumps(record)
        try:
            with open(self.path, "a") as f:
                f.write(line + "\n")
        except OSError as e:
            log.error("Journal write failed: %s", e)
        log.debug("JOURNAL %s", line)
