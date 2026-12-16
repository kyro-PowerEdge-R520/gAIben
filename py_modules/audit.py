"""Thread-safe structured Audit Logger for gAIben.

Maintains an in-memory ring buffer of the last 100 events and persists every
event as JSON Lines (`audit_log.jsonl`) in `DECKY_PLUGIN_RUNTIME_DIR` with
automatic redaction of sensitive user paths and credentials.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import deque
from typing import Any, Deque, Dict, List, Optional


_REDACT_PATTERNS = [
    # User home directories on Linux and macOS
    (re.compile(r"/home/[^/\s\"']+"), "~"),
    (re.compile(r"/Users/[^/\s\"']+"), "~"),
    # Google / Gemini API keys (AIza...)
    (re.compile(r"AIza[0-9A-Za-z_\-]{16,}"), "[REDACTED_API_KEY]"),
    # Common bearer / token patterns
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[^\s,;\"']+"), r"\1=[REDACTED]"),
]


def redact_text(value: str) -> str:
    """Redact sensitive home paths and credential-like strings."""
    if not value:
        return value
    out = value
    for pattern, repl in _REDACT_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def _redact_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, list):
        return [_redact_obj(item) for item in obj]
    if isinstance(obj, dict):
        return {str(k): _redact_obj(v) for k, v in obj.items()}
    return obj


class AuditLogger:
    """Thread-safe ring buffer + JSONL audit trail."""

    def __init__(self, runtime_dir: str, max_events: int = 100) -> None:
        self._runtime_dir = runtime_dir
        self._log_path = os.path.join(runtime_dir, "audit_log.jsonl")
        self._lock = threading.RLock()
        self._buffer: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        os.makedirs(self._runtime_dir, exist_ok=True)
        self._load_existing()

    @property
    def log_path(self) -> str:
        return self._log_path

    def _load_existing(self) -> None:
        if not os.path.isfile(self._log_path):
            return
        try:
            with open(self._log_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        if isinstance(entry, dict):
                            self._buffer.append(entry)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass

    def log_event(
        self,
        category: str,
        action: str,
        status: str,
        details: Optional[Dict[str, Any]] = None,
        command: Optional[List[str]] = None,
        permission: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record a redacted structured event to memory and audit_log.jsonl."""
        entry: Dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "timestamp": time.time(),
            "category": str(category),
            "action": redact_text(str(action)),
            "status": str(status),
            "permission": permission,
            "command": [redact_text(str(arg)) for arg in command] if command else None,
            "details": _redact_obj(details) if details else {},
        }
        with self._lock:
            self._buffer.append(entry)
            try:
                os.makedirs(self._runtime_dir, exist_ok=True)
                with open(self._log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            except OSError:
                pass
        return entry

    def get_events(self, limit: int = 100, category: str = "") -> List[Dict[str, Any]]:
        """Return recent audit events (newest first)."""
        with self._lock:
            events = list(self._buffer)
        if category and category != "all":
            events = [e for e in events if e.get("category") == category]
        events.reverse()
        if limit > 0:
            return events[:limit]
        return events

    def clear(self) -> None:
        """Clear in-memory buffer and truncate audit_log.jsonl."""
        with self._lock:
            self._buffer.clear()
            try:
                with open(self._log_path, "w", encoding="utf-8") as f:
                    f.write("")
            except OSError:
                pass
