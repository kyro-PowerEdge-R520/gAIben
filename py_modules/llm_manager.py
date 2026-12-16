"""Isolated local `llama-server` sidecar manager for gAIben.

Constraints enforced:
- Binds STRICTLY to `127.0.0.1:8181` (never `0.0.0.0`).
- Runs as an isolated child process with `Nice=15` and idle I/O scheduling
  (`ionice -c 3` when available) so inference never crashes Decky Loader or
  causes frame-time spikes.
- Applies hardware-tier flags (`feather`, `portable`, `balanced`, `overdrive`)
  and idle auto-unload timers (60s / 120s / disabled).
- Provides OpenAI-compatible `/v1/chat/completions` with the 6 strict JSON tool
  definitions and optional gAIben Persona toggle.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from py_modules.audit import AuditLogger
from py_modules.env_utils import clean_subprocess_env
from py_modules.hardware_detect import ModeProfile


LLAMA_HOST = "127.0.0.1"
LLAMA_PORT = 8181
LLAMA_BASE_URL = f"http://{LLAMA_HOST}:{LLAMA_PORT}"


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "set_gamescope_fps",
            "description": "Set the Gamescope frame rate limit (15 to 240 FPS).",
            "parameters": {
                "type": "object",
                "properties": {
                    "fps": {
                        "type": "integer",
                        "minimum": 15,
                        "maximum": 240,
                        "description": "Target FPS cap.",
                    }
                },
                "required": ["fps"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_gamescope_fsr",
            "description": "Enable or disable Gamescope FSR upscaling and set sharpness (0 to 20).",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                    "sharpness": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 20,
                    },
                },
                "required": ["enabled", "sharpness"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_gamescope_hdr",
            "description": "Enable or disable Gamescope HDR output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                },
                "required": ["enabled"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_volume",
            "description": "Adjust master or game audio volume (0 to 100 percent).",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {
                        "type": "string",
                        "enum": ["game", "master"],
                    },
                    "level_percent": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 100,
                    },
                },
                "required": ["target", "level_percent"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "capture_screen_context",
            "description": "Capture a single frame from the Gamescope display to answer a visual question.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "Specific visual question about the current game frame.",
                    }
                },
                "required": ["question"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_research",
            "description": "Search the web for game walkthroughs, wikis, or settings (requires internet_research permission).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Concise search query.",
                    }
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
]


def _set_low_priority() -> None:
    """Child process preexec hook: Nice=15 + new session so it isolates from Decky."""
    try:
        os.setsid()
    except OSError:
        pass
    try:
        os.nice(15)
    except OSError:
        pass


def build_system_prompt(gaben_persona: bool) -> str:
    base = (
        "You are gAIben, a strictly local Gamescope AI assistant running on Linux/SteamOS. "
        "Keep answers concise (1-3 short sentences) so they do not interrupt gameplay. "
        "Use the provided tools whenever the user asks to change FPS, FSR, HDR, volume, "
        "inspect the screen, or research a game online. Never fabricate tool results."
    )
    if gaben_persona:
        return (
            base
            + " Adopt a calm, measured, dryly witty tone reminiscent of Gabe Newell: "
            "understated, direct, respectful of the player's time, and occasionally deadpan."
        )
    return base


class LLMManager:
    """Lifecycle and inference client for the local `llama-server` sidecar."""

    def __init__(self, audit_logger: AuditLogger) -> None:
        self._audit = audit_logger
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._active_model_path: Optional[str] = None
        self._active_profile: Optional[ModeProfile] = None
        self._last_activity: float = 0.0
        self._stop_watchdog = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def check_health(self) -> bool:
        """Query `http://127.0.0.1:8181/health` strictly on loopback."""
        if not self.is_running():
            return False
        try:
            req = urllib.request.Request(f"{LLAMA_BASE_URL}/health", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                return resp.status == 200
        except (urllib.error.URLError, OSError, TimeoutError):
            return False

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            running = self.is_running()
            pid = self._proc.pid if running and self._proc else None
            profile_id = self._active_profile.id if self._active_profile else None
            idle_limit = self._active_profile.idle_unload_seconds if self._active_profile else 0
            idle_elapsed = round(time.time() - self._last_activity, 1) if running and self._last_activity else 0.0
            model_name = os.path.basename(self._active_model_path) if self._active_model_path else None

        healthy = self.check_health() if running else False
        return {
            "running": running,
            "healthy": healthy,
            "pid": pid,
            "bind_address": f"{LLAMA_HOST}:{LLAMA_PORT}",
            "model_name": model_name,
            "active_mode": profile_id,
            "idle_unload_seconds": idle_limit,
            "idle_elapsed_seconds": idle_elapsed,
        }

    def build_command(
        self,
        llama_binary: str,
        model_path: str,
        profile: ModeProfile,
    ) -> List[str]:
        """Construct the exact `llama-server` argument list (always 127.0.0.1:8181)."""
        cmd: List[str] = []
        ionice_bin = shutil.which("ionice")
        if ionice_bin:
            # IOSchedulingClass=idle (-c 3)
            cmd.extend([ionice_bin, "-c", "3"])

        cmd.extend(
            [
                llama_binary,
                "--host",
                LLAMA_HOST,
                "--port",
                str(LLAMA_PORT),
                "-m",
                model_path,
                *profile.llama_flags,
            ]
        )
        return cmd

    def start(
        self,
        llama_binary: Optional[str],
        model_path: Optional[str],
        profile: ModeProfile,
    ) -> Dict[str, Any]:
        if not llama_binary or not os.path.isfile(llama_binary):
            return {"ok": False, "error": "llama-server binary not found. Download it in Model Setup."}
        if not model_path or not os.path.isfile(model_path):
            return {"ok": False, "error": "No GGUF model installed. Download a model in Model Setup."}

        with self._lock:
            if self.is_running():
                # Restart if profile or model changed
                if self._active_model_path == model_path and self._active_profile == profile:
                    self._last_activity = time.time()
                    return {"ok": True, "status": self.get_status()}
                self.stop(reason="reconfigure")

            cmd = self.build_command(llama_binary, model_path, profile)
            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    env=clean_subprocess_env(),
                    preexec_fn=_set_low_priority,
                )
            except OSError as exc:
                self._audit.log_event(
                    category="llm",
                    action="llama_server_start",
                    status="error",
                    command=cmd,
                    details={"error": str(exc)},
                )
                return {"ok": False, "error": f"Failed to start llama-server: {exc}"}

            self._active_model_path = model_path
            self._active_profile = profile
            self._last_activity = time.time()
            self._start_watchdog_unlocked()

        self._audit.log_event(
            category="llm",
            action="llama_server_started",
            status="ok",
            command=cmd,
            details={
                "pid": self._proc.pid if self._proc else None,
                "mode": profile.id,
                "bind": f"{LLAMA_HOST}:{LLAMA_PORT}",
                "idle_unload_seconds": profile.idle_unload_seconds,
            },
        )
        return {"ok": True, "status": self.get_status()}

    def stop(self, reason: str = "manual") -> Dict[str, Any]:
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is not None and proc.poll() is None:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except OSError:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except OSError:
                        proc.kill()

        self._audit.log_event(
            category="llm",
            action="llama_server_stopped",
            status="ok",
            details={"reason": reason},
        )
        return {"ok": True}

    def shutdown(self) -> None:
        self._stop_watchdog.set()
        self.stop(reason="plugin_unload")

    def _start_watchdog_unlocked(self) -> None:
        if self._watchdog_thread is not None and self._watchdog_thread.is_alive():
            return
        self._stop_watchdog.clear()
        self._watchdog_thread = threading.Thread(
            target=self._idle_watchdog_loop,
            daemon=True,
            name="gaiben-llm-idle-watchdog",
        )
        self._watchdog_thread.start()

    def _idle_watchdog_loop(self) -> None:
        while not self._stop_watchdog.wait(timeout=5.0):
            with self._lock:
                if not self.is_running() or not self._active_profile:
                    continue
                limit = self._active_profile.idle_unload_seconds
                if limit <= 0:
                    continue
                if time.time() - self._last_activity >= limit:
                    self.stop(reason=f"idle_timeout_{limit}s")

    def chat_completion(
        self,
        user_message: str,
        gaben_persona: bool = True,
        context_note: str = "",
        timeout_seconds: int = 45,
    ) -> Dict[str, Any]:
        """Call local `http://127.0.0.1:8181/v1/chat/completions` with JSON tools."""
        if not self.is_running():
            return {"ok": False, "error": "llama-server is not running."}

        with self._lock:
            self._last_activity = time.time()

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": build_system_prompt(gaben_persona)},
        ]
        if context_note:
            messages.append({"role": "system", "content": f"Current context: {context_note}"})
        messages.append({"role": "user", "content": user_message})

        payload = {
            "model": "local-gaiben",
            "messages": messages,
            "tools": TOOL_DEFINITIONS,
            "tool_choice": "auto",
            "temperature": 0.4,
            "max_tokens": 256,
        }

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{LLAMA_BASE_URL}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError) as exc:
            self._audit.log_event(
                category="llm",
                action="chat_completion",
                status="error",
                details={"error": str(exc)},
            )
            return {"ok": False, "error": f"Local LLM request failed: {exc}"}

        with self._lock:
            self._last_activity = time.time()

        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        reply_text = (msg.get("content") or "").strip()
        tool_calls = msg.get("tool_calls") or []

        self._audit.log_event(
            category="llm",
            action="chat_completion",
            status="ok",
            details={
                "persona": gaben_persona,
                "tool_call_count": len(tool_calls),
                "reply_preview": reply_text[:120],
            },
        )
        return {
            "ok": True,
            "reply": reply_text,
            "tool_calls": tool_calls,
        }
