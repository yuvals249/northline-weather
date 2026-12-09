"""Audit log: one JSON line per question under `var/audit/` (FR-029, data-model.md AuditRecord).

Only the fields listed in the data model are written; no tokens, keys or other personal data.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FIELDS = (
    "time_utc", "user_id", "conversation_id", "question", "narrative", "narrative_source", "narrative_reason", "narrative_basis", "tool_calls",
    "guard", "refused", "refusal_reason", "provider_error", "provider_retries", "provider", "model", "usage", "snapshot_id",
    "config_version", "latency_ms",
)
# D56: written only when present: the model's text when the guard replaced it
OPTIONAL_FIELDS = ("model_text",)


class AuditLog:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> Path:
        now = datetime.now(UTC)
        line = {"time_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        line.update({k: record.get(k) for k in FIELDS if k != "time_utc"})
        line.update({k: record[k] for k in OPTIONAL_FIELDS if k in record})
        path = self.directory / f"{now:%Y-%m-%d}.jsonl"
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(line, sort_keys=True, default=str) + "\n")
        return path
