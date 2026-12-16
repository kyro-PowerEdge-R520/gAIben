"""Structured rotating diagnostic logger (`logs.log`) for gAIben.

Writes rotating logs (max 5 MB, 2 backups) to `<DECKY_PLUGIN_LOG_DIR>/logs.log`
(falling back to `~/homebrew/logs/gAIben/logs.log` or `<runtime_dir>/logs.log`).
Automatically redacts secrets/API keys and provides `log_subprocess(...)` for
untruncated diagnostic traces of external binaries (`piper`, `whisper-cli`,
`pw-record`, `pw-play`, `ollama`, `curl`, `tar`, etc.).
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import shutil
import threading
from collections import deque
from typing import Any, Dict, List, Optional

from py_modules.audit import redact_text


_LOCK = threading.RLock()
_LOG_PATH: str = ""
_CONFIGURED: bool = False

_ENV_KEYS_TO_LOG = (
    "PATH",
    "LD_LIBRARY_PATH",
    "XDG_RUNTIME_DIR",
    "OLLAMA_HOST",
)


class _RedactingFormatter(logging.Formatter):
    """Formatter that redacts API keys, tokens, and user home paths before writing."""

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_text(formatted)


def resolve_log_path(log_dir: str = "", runtime_dir: str = "") -> str:
    """Resolve the target `logs.log` path with sensible Decky fallbacks."""
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        return os.path.join(log_dir, "logs.log")

    homebrew_dir = os.path.expanduser("~/homebrew")
    if os.path.isdir(homebrew_dir):
        fallback_dir = os.path.join(homebrew_dir, "logs", "gAIben")
        os.makedirs(fallback_dir, exist_ok=True)
        return os.path.join(fallback_dir, "logs.log")

    if runtime_dir:
        os.makedirs(runtime_dir, exist_ok=True)
        return os.path.join(runtime_dir, "logs.log")

    tmp_dir = "/tmp/gaiben-logs"
    os.makedirs(tmp_dir, exist_ok=True)
    return os.path.join(tmp_dir, "logs.log")


def init_logger(log_dir: str = "", runtime_dir: str = "") -> str:
    """Initialize (or reconfigure) the rotating file logger and return `logs.log` path."""
    global _LOG_PATH, _CONFIGURED
    with _LOCK:
        target_path = resolve_log_path(log_dir=log_dir, runtime_dir=runtime_dir)
        logger = logging.getLogger("gaiben")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False

        # Close and replace existing handlers if re-initializing to a new path
        for h in list(logger.handlers):
            logger.removeHandler(h)
            try:
                h.close()
            except OSError:
                pass

        handler = logging.handlers.RotatingFileHandler(
            target_path,
            maxBytes=5 * 1024 * 1024,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(
            _RedactingFormatter(
                fmt="%(asctime)s | %(levelname)-7s | %(module)s.%(funcName)s | %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
        _LOG_PATH = target_path
        _CONFIGURED = True
        return target_path


def get_logger() -> logging.Logger:
    """Return the configured `gaiben` logger (initializing lazily if needed)."""
    global _CONFIGURED
    if not _CONFIGURED:
        init_logger()
    return logging.getLogger("gaiben")


def get_log_path() -> str:
    if not _LOG_PATH:
        init_logger()
    return _LOG_PATH


def read_recent_logs(lines: int = 80) -> Dict[str, Any]:
    """Read the last `lines` lines of `logs.log`."""
    path = get_log_path()
    count = max(1, min(int(lines or 80), 500))
    tail: List[str] = []
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                tail = [ln.rstrip("\n") for ln in deque(f, maxlen=count)]
        except OSError as exc:
            tail = [f"Failed to read {path}: {exc}"]
    return {"path": path, "lines": tail}


def log_subprocess(
    tag: str,
    cmd: List[str],
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    returncode: Optional[int] = None,
    stdout: str = "",
    stderr: str = "",
) -> None:
    """Log detailed, untruncated subprocess diagnostics to `logs.log`."""
    logger = get_logger()
    bin_arg = cmd[0] if cmd else ""
    resolved_bin = bin_arg if os.path.isabs(bin_arg) else (shutil.which(bin_arg) or bin_arg)
    bin_exists = bool(resolved_bin and os.path.isfile(resolved_bin))
    bin_exec = bool(resolved_bin and os.access(resolved_bin, os.X_OK))

    env_source = env if env is not None else os.environ
    env_snapshot = {k: env_source.get(k, "<unset>") for k in _ENV_KEYS_TO_LOG}

    level = logging.ERROR if (returncode is not None and returncode != 0) else logging.INFO
    logger.log(
        level,
        "[subprocess:%s] rc=%s | argv=%r | cwd=%r | bin=%s (exists=%s, exec=%s) | env=%r\n"
        "--- stdout ---\n%s\n"
        "--- stderr ---\n%s\n"
        "--- end ---",
        tag,
        returncode,
        cmd,
        cwd,
        resolved_bin,
        bin_exists,
        bin_exec,
        env_snapshot,
        stdout or "<empty>",
        stderr or "<empty>",
    )
