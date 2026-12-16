"""gAIben — Privacy-first, local Gamescope AI Assistant (Decky Loader Plugin)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import asdict
from typing import Any, Dict, List, Optional

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

import decky

from py_modules.actions import ActionRouter
from py_modules.audit import AuditLogger
from py_modules.env_utils import clean_subprocess_env
from py_modules.hardware_detect import (
    VALID_MODES,
    HardwareInfo,
    detect_hardware,
    get_all_mode_profiles,
    resolve_mode_profile,
)
from py_modules.llm_manager import (
    GEMINI_MODELS,
    VALID_GEMINI_MODEL_IDS,
    VALID_PROVIDERS,
    LLMManager,
)
from py_modules.permissions import PermissionDeniedError, PermissionManager
from py_modules.setup_manager import SetupManager
from py_modules.tts_pipeline import TTSPipeline
from py_modules.vision_capture import VisionCapture
from py_modules.voice_pipeline import VoicePipeline


class Plugin:
    """Decky Loader entry point for gAIben."""

    def _ensure_initialized(self) -> None:
        if getattr(self, "_initialized", False):
            return
        self._settings_dir = decky.DECKY_PLUGIN_SETTINGS_DIR
        self._runtime_dir = decky.DECKY_PLUGIN_RUNTIME_DIR
        os.makedirs(self._settings_dir, exist_ok=True)
        os.makedirs(self._runtime_dir, exist_ok=True)

        self.audit = AuditLogger(self._runtime_dir)
        self.permissions = PermissionManager(self._settings_dir, audit_logger=self.audit)
        self.hardware: HardwareInfo = detect_hardware()
        self._settings_path = os.path.join(self._settings_dir, "settings.json")
        self._settings: Dict[str, Any] = self._load_settings()

        self.setup = SetupManager(self._runtime_dir, audit_logger=self.audit)
        self.llm = LLMManager(
            audit_logger=self.audit,
            runtime_dir=self._runtime_dir,
            permissions=self.permissions,
        )
        self.setup.set_ensure_ollama_callback(self._ensure_ollama_running_sync)
        self.vision = VisionCapture(self.permissions, audit_logger=self.audit)
        self.tts = TTSPipeline(self.permissions, self.setup, audit_logger=self.audit)
        self.actions = ActionRouter(
            self.permissions,
            audit_logger=self.audit,
            vision_callback=self.vision.capture_single_frame,
        )
        self.voice = VoicePipeline(
            self.permissions,
            self.setup,
            audit_logger=self.audit,
            on_transcript=self._handle_voice_transcript_sync,
        )
        self.voice.load_wake_words(self._settings.get("wake_words"))
        self._initialized = True

    def _default_settings(self) -> Dict[str, Any]:
        return {
            "setup_completed": False,
            "mode_override": "auto",
            "llm_provider": "ollama",
            "gemini_model": "gemini-4-hydrogen",
            "gemini_api_key": "",
            "gaben_persona": True,
            "selected_model_id": "",
            "wake_words": None,
        }

    def _load_settings(self) -> Dict[str, Any]:
        defaults = self._default_settings()
        if os.path.isfile(self._settings_path):
            try:
                with open(self._settings_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    defaults.update(raw)
            except (OSError, json.JSONDecodeError):
                pass
        return defaults

    def _save_settings(self) -> None:
        try:
            tmp_path = f"{self._settings_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._settings, f, indent=2)
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, self._settings_path)
        except OSError:
            pass

    @staticmethod
    def _mask_api_key(key: str) -> str:
        k = (key or "").strip()
        if not k:
            return ""
        if len(k) <= 8:
            return "••••"
        return f"{k[:4]}••••{k[-4:]}"

    def _active_profile(self):
        return resolve_mode_profile(self._settings.get("mode_override", "auto"), self.hardware)

    def _ensure_ollama_running_sync(self) -> bool:
        profile = self._active_profile()
        ollama_bin = self.setup.find_binary("ollama")
        preferred_tag = self._settings.get("selected_model_id") or profile.recommended_model_id
        res = self.llm.start(ollama_bin, preferred_tag, profile)
        return bool(res.get("ok"))

    def _handle_voice_transcript_sync(self, transcript: str, source: str) -> Dict[str, Any]:
        """Synchronous voice-to-LLM-to-action-to-TTS handler used by voice threads."""
        provider = str(self._settings.get("llm_provider", "ollama")).strip().lower()
        if provider == "ollama" and not self.llm.is_running():
            profile = self._active_profile()
            ollama_bin = self.setup.find_binary("ollama")
            preferred_tag = self._settings.get("selected_model_id") or profile.recommended_model_id
            start_res = self.llm.start(ollama_bin, preferred_tag, profile)
            if not start_res.get("ok"):
                return {"ok": False, "error": start_res.get("error", "Local Ollama unavailable")}

        try:
            res = self.llm.chat_completion(
                user_message=transcript,
                gaben_persona=bool(self._settings.get("gaben_persona", True)),
                provider=provider,
                gemini_api_key=str(self._settings.get("gemini_api_key", "")),
                gemini_model=str(self._settings.get("gemini_model", "gemini-4-hydrogen")),
            )
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc)}

        if not res.get("ok"):
            return res

        action_results: List[Dict[str, Any]] = []
        for tc in res.get("tool_calls") or []:
            fn = tc.get("function") or {}
            name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")
            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
            except json.JSONDecodeError:
                parsed_args = {}
            action_results.append(self.actions.propose_action(name, parsed_args, source=source))

        reply_text = res.get("reply", "")
        if reply_text and self.permissions.is_enabled("tts_output"):
            try:
                self.tts.speak(reply_text)
            except PermissionDeniedError:
                pass

        return {
            "ok": True,
            "reply": reply_text,
            "actions": action_results,
            "pending_actions": self.actions.get_pending_actions(),
        }

    async def _main(self) -> None:
        self.loop = asyncio.get_event_loop()
        await asyncio.to_thread(self._ensure_initialized)
        self.voice.sync_background_listeners()
        profile = self._active_profile()
        decky.logger.info(
            "gAIben initialized on %s (RAM: %.1f GB, VRAM: %.1f GB dedicated=%s, mode=%s)",
            self.hardware.device_name,
            self.hardware.ram_gb,
            self.hardware.vram_gb,
            self.hardware.is_dedicated_vram,
            profile.id,
        )
        self.audit.log_event(
            category="system",
            action="plugin_started",
            status="ok",
            details={
                "device": self.hardware.device_name,
                "active_mode": profile.id,
                "mode_override": self._settings.get("mode_override", "auto"),
            },
        )

    async def _unload(self) -> None:
        if getattr(self, "_initialized", False):
            self.voice.shutdown()
            self.llm.shutdown()
            self.audit.log_event(category="system", action="plugin_unloaded", status="ok")
        decky.logger.info("gAIben unloaded cleanly.")

    async def _uninstall(self) -> None:
        if getattr(self, "_initialized", False):
            self.voice.shutdown()
            self.llm.shutdown()
        decky.logger.info("gAIben uninstalled.")

    async def _migration(self) -> None:
        decky.logger.info("gAIben migration check complete.")

    # ------------------------------------------------------------------
    # Phase 1 RPCs: Health, Hardware Detection, Permissions, Audit Log
    # ------------------------------------------------------------------

    async def get_health(self) -> Dict[str, Any]:
        self._ensure_initialized()
        profile = self._active_profile()
        return {
            "status": "ok",
            "plugin": "gAIben",
            "version": getattr(decky, "DECKY_PLUGIN_VERSION", "0.1.0"),
            "active_mode": profile.id,
            "mode_override": self._settings.get("mode_override", "auto"),
            "runtime_dir": self._runtime_dir,
            "settings_dir": self._settings_dir,
            "audit_event_count": len(self.audit.get_events(limit=100)),
            "llm_running": self.llm.is_running(),
        }

    async def get_hardware_info(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        mode_override = self._settings.get("mode_override", "auto")
        active_profile = self._active_profile()
        return {
            "hardware": self.hardware.to_dict(),
            "mode_override": mode_override,
            "active_profile": asdict(active_profile),
            "available_profiles": get_all_mode_profiles(),
        }

    async def set_hardware_mode(self, mode: str) -> Dict[str, Any]:
        self._ensure_initialized()
        normalized = (mode or "auto").strip().lower()
        if normalized not in VALID_MODES:
            return {"ok": False, "error": f"Invalid mode '{mode}'. Must be one of {VALID_MODES}."}
        self._settings["mode_override"] = normalized
        self._save_settings()
        active_profile = self._active_profile()
        self.audit.log_event(
            category="system",
            action="set_hardware_mode",
            status="ok",
            details={"mode_override": normalized, "active_mode": active_profile.id},
        )
        return {
            "ok": True,
            "mode_override": normalized,
            "active_profile": asdict(active_profile),
        }

    async def get_permissions(self) -> Dict[str, bool]:
        self._ensure_initialized()
        return self.permissions.get_all()

    async def set_permission(self, key: str, value: bool) -> Dict[str, Any]:
        self._ensure_initialized()
        try:
            updated = self.permissions.set_permission(key, value)
            self.voice.sync_background_listeners()
            return {"ok": True, "permissions": updated}
        except (PermissionDeniedError, ValueError) as exc:
            return {
                "ok": False,
                "error": str(exc),
                "permissions": self.permissions.get_all(),
            }

    async def get_audit_log(self, limit: int = 100, category: str = "") -> List[Dict[str, Any]]:
        self._ensure_initialized()
        return self.audit.get_events(limit=limit, category=category)

    async def clear_audit_log(self) -> Dict[str, Any]:
        self._ensure_initialized()
        self.audit.clear()
        self.audit.log_event(category="system", action="audit_log_cleared", status="ok")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Phase 2 RPCs: Local LLM Sidecar & Transparent Model Setup
    # ------------------------------------------------------------------

    async def get_llm_status(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        status = await asyncio.to_thread(self.llm.get_status)
        api_key = str(self._settings.get("gemini_api_key", "")).strip()
        status["provider"] = str(self._settings.get("llm_provider", "ollama"))
        status["gemini_model"] = str(self._settings.get("gemini_model", "gemini-4-hydrogen"))
        status["gemini_models"] = GEMINI_MODELS
        status["gemini_api_key_set"] = bool(api_key)
        status["gemini_api_key_masked"] = self._mask_api_key(api_key)
        status["cloud_llm_permitted"] = self.permissions.is_enabled("cloud_llm")
        status["settings_path"] = self._settings_path
        status["gaben_persona"] = bool(self._settings.get("gaben_persona", True))
        status["selected_model_id"] = self._settings.get("selected_model_id", "")
        return status

    async def set_llm_provider(self, provider: str) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        norm = (provider or "ollama").strip().lower()
        if norm not in VALID_PROVIDERS:
            return {"ok": False, "error": f"Invalid provider '{provider}'. Use 'ollama' or 'gemini'."}
        self._settings["llm_provider"] = norm
        self._save_settings()
        self.audit.log_event(
            category="llm",
            action="set_llm_provider",
            status="ok",
            details={"provider": norm},
        )
        return {"ok": True, "provider": norm}

    async def set_gemini_model(self, model: str) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        norm = (model or "").strip()
        if norm not in VALID_GEMINI_MODEL_IDS:
            return {"ok": False, "error": f"Unsupported Gemini model '{model}'."}
        self._settings["gemini_model"] = norm
        self._save_settings()
        self.audit.log_event(
            category="llm",
            action="set_gemini_model",
            status="ok",
            details={"gemini_model": norm},
        )
        return {"ok": True, "gemini_model": norm}

    async def set_gemini_api_key(self, api_key: str) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        cleaned = (api_key or "").strip()
        self._settings["gemini_api_key"] = cleaned
        self._save_settings()
        self.audit.log_event(
            category="llm",
            action="set_gemini_api_key",
            status="ok",
            details={"configured": bool(cleaned)},
        )
        return {
            "ok": True,
            "gemini_api_key_set": bool(cleaned),
            "gemini_api_key_masked": self._mask_api_key(cleaned),
        }

    async def test_gemini_connection(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        api_key = str(self._settings.get("gemini_api_key", ""))
        model = str(self._settings.get("gemini_model", "gemini-4-hydrogen"))
        try:
            return await asyncio.to_thread(self.llm.test_gemini_connection, api_key, model)
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc)}

    async def set_gaben_persona(self, enabled: bool) -> Dict[str, Any]:
        self._ensure_initialized()
        self._settings["gaben_persona"] = bool(enabled)
        self._save_settings()
        self.audit.log_event(
            category="llm",
            action="set_gaben_persona",
            status="ok",
            details={"enabled": bool(enabled)},
        )
        return {"ok": True, "gaben_persona": bool(enabled)}

    async def select_model(self, model_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        self._settings["selected_model_id"] = str(model_id or "")
        self._save_settings()
        self.audit.log_event(
            category="llm",
            action="select_model",
            status="ok",
            details={"model_id": model_id},
        )
        return {"ok": True, "selected_model_id": self._settings["selected_model_id"]}

    async def start_llm_server(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        profile = self._active_profile()
        ollama_bin = self.setup.find_binary("ollama")
        preferred_tag = self._settings.get("selected_model_id") or profile.recommended_model_id
        return await asyncio.to_thread(self.llm.start, ollama_bin, preferred_tag, profile)

    async def stop_llm_server(self) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.llm.stop(reason="manual")

    async def get_setup_status(self) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.setup.get_status()

    async def start_download(self, item_ids: List[str]) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.setup.start_download(item_ids)

    async def cancel_download(self) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.setup.cancel_download()

    # ------------------------------------------------------------------
    # Phase 3 RPCs: Action Router, Confirmation Queue & Suggestions
    # ------------------------------------------------------------------

    async def get_pending_actions(self) -> List[Dict[str, Any]]:
        self._ensure_initialized()
        return self.actions.get_pending_actions()

    async def propose_action(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.actions.propose_action(tool_name, arguments, source="qam")

    async def approve_action(self, action_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.actions.approve_action(action_id)

    async def reject_action(self, action_id: str) -> Dict[str, Any]:
        self._ensure_initialized()
        return self.actions.reject_action(action_id)

    async def get_suggestions(self) -> Dict[str, Any]:
        self._ensure_initialized()
        try:
            return self.actions.get_telemetry_and_suggestions(
                is_handheld=self.hardware.is_handheld
            )
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc), "suggestions": []}

    async def send_text_prompt(self, prompt: str) -> Dict[str, Any]:
        self._ensure_initialized()
        res = await asyncio.to_thread(self._handle_voice_transcript_sync, prompt, "text_prompt")
        if res.get("ok"):
            self.voice.set_last_interaction(prompt, res.get("reply", ""))
        return res

    # ------------------------------------------------------------------
    # Phase 4 RPCs: Push-to-Talk, Wake Words, Piper TTS & Vision
    # ------------------------------------------------------------------

    async def get_voice_status(self) -> Dict[str, Any]:
        self._ensure_initialized()
        status = self.voice.get_status()
        status["tts"] = self.tts.get_status()
        return status

    async def set_wake_word(self, word: str, enabled: bool) -> Dict[str, Any]:
        self._ensure_initialized()
        try:
            updated = self.voice.set_wake_word(word, enabled)
            self._settings["wake_words"] = updated
            self._save_settings()
            return {"ok": True, "wake_words": updated}
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "wake_words": self.voice.get_wake_words()}

    async def trigger_push_to_talk(self) -> Dict[str, Any]:
        self._ensure_initialized()
        try:
            return await asyncio.to_thread(self.voice.trigger_push_to_talk)
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc)}

    async def test_gaben_voice(self) -> Dict[str, Any]:
        self._ensure_initialized()
        try:
            return await asyncio.to_thread(self.tts.test_voice)
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc)}

    # ------------------------------------------------------------------
    # Beta Build Info & Manual On-Demand Git Updater
    # ------------------------------------------------------------------

    def _read_build_info_sync(self) -> Dict[str, Any]:
        plugin_dir = getattr(decky, "DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__)))
        info: Dict[str, Any] = {
            "version": getattr(decky, "DECKY_PLUGIN_VERSION", "0.1.0"),
            "commit": "unknown",
            "repo_dir": "",
        }
        build_info_path = os.path.join(plugin_dir, "build_info.json")
        if os.path.isfile(build_info_path):
            try:
                with open(build_info_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    info.update({k: v for k, v in raw.items() if v is not None})
            except (OSError, json.JSONDecodeError):
                pass

        # Fallback: locate local git checkout if repo_dir not stamped or missing
        candidates: List[str] = []
        if info.get("repo_dir"):
            candidates.append(str(info["repo_dir"]))
        user_home = getattr(decky, "DECKY_USER_HOME", os.path.expanduser("~"))
        candidates.extend([os.path.join(user_home, "gAIben"), plugin_dir])

        resolved_repo: Optional[str] = None
        for cand in candidates:
            if os.path.isfile(os.path.join(cand, "scripts", "beta_update.sh")) and os.path.isdir(
                os.path.join(cand, ".git")
            ):
                resolved_repo = cand
                break

        if resolved_repo:
            info["repo_dir"] = resolved_repo
            if info["commit"] == "unknown":
                try:
                    res = subprocess.run(
                        ["git", "-C", resolved_repo, "rev-parse", "--short", "HEAD"],
                        capture_output=True,
                        text=True,
                        timeout=3,
                        check=False,
                        shell=False,
                        env=clean_subprocess_env(),
                    )
                    if res.returncode == 0 and res.stdout.strip():
                        info["commit"] = res.stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    pass

        return info

    async def get_build_info(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        return await asyncio.to_thread(self._read_build_info_sync)

    async def run_beta_update(self) -> Dict[str, Any]:
        """Explicit user-triggered beta update via scripts/beta_update.sh (never runs automatically)."""
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)

        info = await asyncio.to_thread(self._read_build_info_sync)
        repo_dir = info.get("repo_dir") or ""
        script_path = os.path.join(repo_dir, "scripts", "beta_update.sh") if repo_dir else ""

        if not script_path or not os.path.isfile(script_path):
            msg = "Local gAIben git repo not found. Run ~/gAIben/scripts/beta_update.sh from a terminal."
            self.audit.log_event(
                category="system",
                action="beta_update",
                status="error",
                details={"error": msg},
            )
            return {"ok": False, "error": msg}

        self.audit.log_event(
            category="system",
            action="beta_update_started",
            status="ok",
            command=["bash", script_path],
            details={"previous_commit": info.get("commit", "unknown")},
        )

        def _exec_update() -> Dict[str, Any]:
            clean_env = clean_subprocess_env()
            try:
                res = subprocess.run(
                    ["bash", script_path],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                    shell=False,
                    env=clean_env,
                )
                commit_res = subprocess.run(
                    ["git", "-C", repo_dir, "rev-parse", "--short", "HEAD"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                    shell=False,
                    env=clean_env,
                )
                new_commit = commit_res.stdout.strip() if commit_res.returncode == 0 else info.get("commit", "unknown")
                output = (res.stdout or "").strip()
                err = (res.stderr or "").strip()
                ok = res.returncode == 0
                return {
                    "ok": ok,
                    "commit": new_commit,
                    "output": output[-500:] if output else "",
                    "error": err[-300:] if not ok else "",
                }
            except (OSError, subprocess.SubprocessError) as exc:
                return {"ok": False, "commit": info.get("commit", "unknown"), "error": str(exc)}

        result = await asyncio.to_thread(_exec_update)
        self.audit.log_event(
            category="system",
            action="beta_update_finished",
            status="ok" if result.get("ok") else "error",
            command=["bash", script_path],
            details={
                "commit": result.get("commit"),
                "error": result.get("error", ""),
            },
        )
        return result

    # ------------------------------------------------------------------
    # First-Run Setup Walkthrough & Reset All Settings
    # ------------------------------------------------------------------

    async def get_setup_completed(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        return {"setup_completed": bool(self._settings.get("setup_completed", False))}

    async def complete_setup(self) -> Dict[str, Any]:
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        self._settings["setup_completed"] = True
        self._save_settings()
        self.audit.log_event(
            category="system",
            action="setup_walkthrough_completed",
            status="ok",
        )
        return {"ok": True, "setup_completed": True}

    async def reset_all_settings(self) -> Dict[str, Any]:
        """Reset settings.json and permissions.json to strict defaults and re-arm SetupWizard."""
        if not getattr(self, "_initialized", False):
            await asyncio.to_thread(self._ensure_initialized)
        self._settings = self._default_settings()
        self._save_settings()
        perms = self.permissions.reset_all()
        self.voice.sync_background_listeners()
        self.audit.log_event(
            category="system",
            action="reset_all_settings",
            status="ok",
            details={"setup_completed": False, "mode_override": "auto"},
        )
        return {
            "ok": True,
            "setup_completed": False,
            "permissions": perms,
        }
