"""Local Ollama LLM backend manager for gAIben (`127.0.0.1:11434`).

Constraints enforced:
- Binds STRICTLY to `OLLAMA_HOST=127.0.0.1:11434` (never `0.0.0.0`).
- Detects `ollama` in order:
    1. System PATH (`shutil.which("ollama")`)
    2. Plugin-local binary in `DECKY_PLUGIN_RUNTIME_DIR/bin/ollama`
- Reuses an already-running local Ollama daemon on `127.0.0.1:11434` when
  present; otherwise spawns `ollama serve` as a low-priority child process
  (`Nice=15`, `ionice -c 3`, `clean_subprocess_env()`).
- Applies hardware-tier `keep_alive` timers (`60s` Feather, `120s` Portable,
  `-1` resident for Balanced/Overdrive) and calls Ollama's `/api/chat`
  endpoint with native JSON tool definitions and optional gAIben Persona.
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
from typing import Any, Dict, List, Optional, Tuple

from py_modules.audit import AuditLogger
from py_modules.env_utils import build_ssl_context, clean_subprocess_env
from py_modules.hardware_detect import ModeProfile
from py_modules.logger import get_logger
from py_modules.permissions import PermissionManager, require_permission


OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434
OLLAMA_HOST_PORT = f"{OLLAMA_HOST}:{OLLAMA_PORT}"
OLLAMA_BASE_URL = f"http://{OLLAMA_HOST_PORT}"

VALID_PROVIDERS = ("ollama", "gemini")
GEMINI_OPENAI_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GEMINI_MODELS: List[Dict[str, str]] = [
    {"id": "gemini-3.5-flash-lite", "label": "Gemini 3.5 Flash-Lite (Fastest / Low-Cost)"},
    {"id": "gemini-4-hydrogen", "label": "Gemini 4 Hydrogen (Balanced Default)"},
    {"id": "gemini-4-neon", "label": "Gemini 4 Neon (Deep Reasoning)"},
]
VALID_GEMINI_MODEL_IDS = {m["id"] for m in GEMINI_MODELS}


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


def detect_ollama_binary(runtime_dir: str) -> Tuple[Optional[str], str]:
    """Detect `ollama` in order: (1) system PATH, (2) plugin-local runtime_dir/bin.

    Returns `(binary_path, source)` where source is `"system"`, `"plugin_local"`, or `"missing"`.
    """
    sys_bin = shutil.which("ollama")
    if sys_bin:
        return (sys_bin, "system")

    local_candidates = [
        os.path.join(runtime_dir, "bin", "ollama"),
        os.path.join(runtime_dir, "ollama", "bin", "ollama"),
    ]
    for path in local_candidates:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return (path, "plugin_local")

    return (None, "missing")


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
    """Lifecycle and inference client for local Ollama (`127.0.0.1:11434`) and optional Gemini API."""

    def __init__(
        self,
        audit_logger: AuditLogger,
        runtime_dir: str = "",
        permissions: Optional[PermissionManager] = None,
    ) -> None:
        self._audit = audit_logger
        self._runtime_dir = runtime_dir
        self.permissions = permissions
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._managed_by_gaiben: bool = False
        self._active_model: Optional[str] = None
        self._active_profile: Optional[ModeProfile] = None
        self._last_activity: float = 0.0

    def _has_child_proc(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def check_health(self) -> bool:
        """Query `http://127.0.0.1:11434/api/tags` strictly on loopback."""
        try:
            req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                return resp.status == 200
        except (urllib.error.URLError, OSError, TimeoutError):
            return False

    def is_running(self) -> bool:
        return self._has_child_proc() or self.check_health()

    def list_local_models(self) -> List[str]:
        """Return list of model tags currently pulled into local Ollama."""
        try:
            req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [str(m.get("name", "")) for m in (data.get("models") or []) if m.get("name")]
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
            return []

    def get_status(self) -> Dict[str, Any]:
        ollama_bin, ollama_source = detect_ollama_binary(self._runtime_dir)
        healthy = self.check_health()
        child_alive = self._has_child_proc()
        running = child_alive or healthy

        with self._lock:
            pid = self._proc.pid if child_alive and self._proc else None
            profile_id = self._active_profile.id if self._active_profile else None
            idle_limit = self._active_profile.idle_unload_seconds if self._active_profile else 0
            keep_alive = self._active_profile.ollama_keep_alive if self._active_profile else "60s"
            idle_elapsed = (
                round(time.time() - self._last_activity, 1)
                if running and self._last_activity
                else 0.0
            )
            model_name = self._active_model
            managed = self._managed_by_gaiben and child_alive

        return {
            "running": running,
            "healthy": healthy,
            "pid": pid,
            "managed_by_gaiben": managed,
            "ollama_source": ollama_source,
            "ollama_path": ollama_bin,
            "bind_address": OLLAMA_HOST_PORT,
            "model_name": model_name,
            "active_mode": profile_id,
            "keep_alive": keep_alive,
            "idle_unload_seconds": idle_limit,
            "idle_elapsed_seconds": idle_elapsed,
        }

    def build_serve_command(self, ollama_binary: str) -> Tuple[List[str], Dict[str, str]]:
        """Construct `ollama serve` command and sanitized loopback-only env."""
        cmd: List[str] = []
        ionice_bin = shutil.which("ionice")
        if ionice_bin:
            cmd.extend([ionice_bin, "-c", "3"])
        cmd.extend([ollama_binary, "serve"])

        env = clean_subprocess_env()
        env["OLLAMA_HOST"] = OLLAMA_HOST_PORT
        return (cmd, env)

    def start(
        self,
        ollama_binary: Optional[str],
        model_tag: Optional[str],
        profile: ModeProfile,
    ) -> Dict[str, Any]:
        """Ensure local Ollama is running on `127.0.0.1:11434` (reusing if already up)."""
        with self._lock:
            self._active_model = model_tag or profile.recommended_model_id
            self._active_profile = profile
            self._last_activity = time.time()

        # Reuse an already-running local Ollama daemon (e.g., systemd ollama.service)
        if self.check_health():
            with self._lock:
                if not self._has_child_proc():
                    self._managed_by_gaiben = False
            self._audit.log_event(
                category="llm",
                action="ollama_reused_existing",
                status="ok",
                details={
                    "bind": OLLAMA_HOST_PORT,
                    "model": self._active_model,
                    "mode": profile.id,
                    "keep_alive": profile.ollama_keep_alive,
                },
            )
            return {"ok": True, "reused": True, "status": self.get_status()}

        if not ollama_binary or not os.path.isfile(ollama_binary):
            return {
                "ok": False,
                "error": (
                    "Ollama binary not found. Click 'Download Local Runtime & Model' "
                    "or install system Ollama (e.g. sudo pacman -S ollama-rocm)."
                ),
            }

        with self._lock:
            cmd, env = self.build_serve_command(ollama_binary)
            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    env=env,
                    preexec_fn=_set_low_priority,
                )
                self._managed_by_gaiben = True
            except OSError as exc:
                self._audit.log_event(
                    category="llm",
                    action="ollama_serve_start",
                    status="error",
                    command=cmd,
                    details={"error": str(exc)},
                )
                return {"ok": False, "error": f"Failed to start ollama serve: {exc}"}

        # Wait briefly (up to 4s) for Ollama HTTP API to come online
        for _ in range(8):
            if self.check_health():
                break
            time.sleep(0.5)

        self._audit.log_event(
            category="llm",
            action="ollama_serve_started",
            status="ok",
            command=cmd,
            details={
                "pid": self._proc.pid if self._proc else None,
                "bind": OLLAMA_HOST_PORT,
                "model": self._active_model,
                "mode": profile.id,
                "keep_alive": profile.ollama_keep_alive,
            },
        )
        return {"ok": True, "status": self.get_status()}

    def stop(self, reason: str = "manual") -> Dict[str, Any]:
        with self._lock:
            proc = self._proc
            managed = self._managed_by_gaiben
            self._proc = None
            self._managed_by_gaiben = False
            if managed and proc is not None and proc.poll() is None:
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
            action="ollama_stopped",
            status="ok",
            details={"reason": reason, "managed": managed},
        )
        return {"ok": True}

    def shutdown(self) -> None:
        self.stop(reason="plugin_unload")

    def chat_completion(
        self,
        user_message: str,
        gaben_persona: bool = True,
        context_note: str = "",
        timeout_seconds: int = 60,
        provider: str = "ollama",
        gemini_api_key: str = "",
        gemini_model: str = "gemini-4-hydrogen",
    ) -> Dict[str, Any]:
        """Route inference to local Ollama (`127.0.0.1:11434`) or permission-gated Gemini API."""
        if (provider or "ollama").strip().lower() == "gemini":
            return self._gemini_chat_completion(
                user_message=user_message,
                gaben_persona=gaben_persona,
                context_note=context_note,
                api_key=gemini_api_key,
                model=gemini_model,
                timeout_seconds=timeout_seconds,
            )
        return self._ollama_chat_completion(
            user_message=user_message,
            gaben_persona=gaben_persona,
            context_note=context_note,
            timeout_seconds=timeout_seconds,
        )

    @require_permission("cloud_llm")
    def _gemini_chat_completion(
        self,
        user_message: str,
        gaben_persona: bool = True,
        context_note: str = "",
        api_key: str = "",
        model: str = "gemini-4-hydrogen",
        timeout_seconds: int = 45,
    ) -> Dict[str, Any]:
        """Call Google Gemini OpenAI-compatible `/chat/completions` (requires `cloud_llm`)."""
        key = (api_key or "").strip()
        if not key:
            return {
                "ok": False,
                "error": "Gemini API key is not configured. Enter it in Model Setup or settings.json.",
            }
        chosen_model = model if model in VALID_GEMINI_MODEL_IDS else "gemini-4-hydrogen"

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": build_system_prompt(gaben_persona)},
        ]
        if context_note:
            messages.append({"role": "system", "content": f"Current context: {context_note}"})
        messages.append({"role": "user", "content": user_message})

        payload: Dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "tools": TOOL_DEFINITIONS,
            "tool_choice": "auto",
            "temperature": 0.4,
            "max_tokens": 256,
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            GEMINI_OPENAI_CHAT_URL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "gAIben-Decky-Plugin/0.1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_seconds, context=build_ssl_context()) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:200]
            except OSError:
                pass
            self._audit.log_event(
                category="llm",
                action="gemini_chat_completion",
                status="error",
                permission="cloud_llm",
                details={"model": chosen_model, "http_status": exc.code, "error": err_body},
            )
            get_logger().error("Gemini HTTP %s (model=%s): %s", exc.code, chosen_model, err_body)
            return {"ok": False, "error": f"Gemini API HTTP {exc.code}: {err_body or exc.reason}"}
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError) as exc:
            self._audit.log_event(
                category="llm",
                action="gemini_chat_completion",
                status="error",
                permission="cloud_llm",
                details={"model": chosen_model, "error": str(exc)},
            )
            return {"ok": False, "error": f"Gemini API request failed: {exc}"}

        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        reply_text = (msg.get("content") or "").strip()
        tool_calls = msg.get("tool_calls") or []

        self._audit.log_event(
            category="llm",
            action="gemini_chat_completion",
            status="ok",
            permission="cloud_llm",
            details={
                "provider": "gemini",
                "model": chosen_model,
                "persona": gaben_persona,
                "tool_call_count": len(tool_calls),
                "reply_preview": reply_text[:120],
            },
        )
        return {
            "ok": True,
            "provider": "gemini",
            "model": chosen_model,
            "reply": reply_text,
            "tool_calls": tool_calls,
        }

    @require_permission("cloud_llm")
    def test_gemini_connection(self, api_key: str, model: str = "gemini-4-hydrogen") -> Dict[str, Any]:
        """Verify Gemini API key and connectivity with a minimal ping (requires `cloud_llm`)."""
        key = (api_key or "").strip()
        if not key:
            return {"ok": False, "error": "Please enter a Gemini API key first."}
        chosen_model = model if model in VALID_GEMINI_MODEL_IDS else "gemini-4-hydrogen"

        payload = {
            "model": chosen_model,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "max_tokens": 8,
            "temperature": 0.0,
        }
        req = urllib.request.Request(
            GEMINI_OPENAI_CHAT_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "User-Agent": "gAIben-Decky-Plugin/0.1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15, context=build_ssl_context()) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            reply = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            self._audit.log_event(
                category="llm",
                action="gemini_connection_test",
                status="ok",
                permission="cloud_llm",
                details={"model": chosen_model},
            )
            return {"ok": True, "model": chosen_model, "reply": reply or "OK"}
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:200]
            except OSError:
                pass
            self._audit.log_event(
                category="llm",
                action="gemini_connection_test",
                status="error",
                permission="cloud_llm",
                details={"model": chosen_model, "http_status": exc.code},
            )
            return {"ok": False, "error": f"HTTP {exc.code}: {err_body or exc.reason}"}
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError) as exc:
            self._audit.log_event(
                category="llm",
                action="gemini_connection_test",
                status="error",
                permission="cloud_llm",
                details={"model": chosen_model, "error": str(exc)},
            )
            return {"ok": False, "error": str(exc)}

    def _ollama_chat_completion(
        self,
        user_message: str,
        gaben_persona: bool = True,
        context_note: str = "",
        timeout_seconds: int = 60,
    ) -> Dict[str, Any]:
        """Call local `http://127.0.0.1:11434/api/chat` with tools and hardware `keep_alive`."""
        if not self.check_health():
            return {"ok": False, "error": "Local Ollama is not running on 127.0.0.1:11434."}

        with self._lock:
            self._last_activity = time.time()
            profile = self._active_profile
            model_tag = self._active_model or (profile.recommended_model_id if profile else "qwen3.5:4b")

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": build_system_prompt(gaben_persona)},
        ]
        if context_note:
            messages.append({"role": "system", "content": f"Current context: {context_note}"})
        messages.append({"role": "user", "content": user_message})

        options: Dict[str, Any] = {"temperature": 0.4}
        keep_alive: Any = "60s"
        if profile:
            options["num_ctx"] = profile.num_ctx
            if profile.num_threads > 0:
                options["num_thread"] = profile.num_threads
            if not profile.gpu_offload:
                options["num_gpu"] = 0
            keep_alive = -1 if profile.ollama_keep_alive == "-1" else profile.ollama_keep_alive

        payload: Dict[str, Any] = {
            "model": model_tag,
            "messages": messages,
            "tools": TOOL_DEFINITIONS,
            "stream": False,
            "keep_alive": keep_alive,
            "options": options,
        }

        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/chat",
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
                details={"error": str(exc), "model": model_tag},
            )
            get_logger().error("Ollama chat_completion error (model=%s): %s", model_tag, exc)
            return {"ok": False, "error": f"Local Ollama request failed: {exc}"}

        with self._lock:
            self._last_activity = time.time()

        msg = data.get("message") or {}
        reply_text = (msg.get("content") or "").strip()
        tool_calls = msg.get("tool_calls") or []

        self._audit.log_event(
            category="llm",
            action="chat_completion",
            status="ok",
            details={
                "model": model_tag,
                "persona": gaben_persona,
                "keep_alive": keep_alive,
                "tool_call_count": len(tool_calls),
                "reply_preview": reply_text[:120],
            },
        )
        return {
            "ok": True,
            "reply": reply_text,
            "tool_calls": tool_calls,
        }
