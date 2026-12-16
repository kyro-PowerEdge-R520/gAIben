"""Permission-gated tool action router, confirmation queue, and telemetry suggestions.

Every tool handler is decorated with `@require_permission(...)`, validates all
argument bounds strictly, passes commands as argument lists (`shell=False`),
and records every attempt and exact command to `AuditLogger`.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Dict, List, Optional

from py_modules.audit import AuditLogger
from py_modules.env_utils import build_ssl_context, clean_subprocess_env
from py_modules.permissions import (
    PermissionDeniedError,
    PermissionManager,
    require_permission,
)


GAMESCOPE_BUS_SERVICE = "org.steampowered.Gamescope"
GAMESCOPE_BUS_PATH = "/org/steampowered/Gamescope"
GAMESCOPE_BUS_IFACE = "org.steampowered.Gamescope"


def _run_cmd(cmd: List[str], timeout: int = 5) -> Dict[str, Any]:
    """Execute a command safely with shell=False and return structured output."""
    if not cmd or not shutil.which(cmd[0]):
        return {
            "ok": False,
            "returncode": -1,
            "stdout": "",
            "stderr": f"Command not found on system: {cmd[0] if cmd else ''}",
        }
    try:
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
            env=clean_subprocess_env(),
        )
        return {
            "ok": res.returncode == 0,
            "returncode": res.returncode,
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc)}


def _read_first_int(path: str) -> Optional[int]:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            val = f.read().strip()
        return int(val)
    except (OSError, ValueError):
        return None


def _summarize_action(tool_name: str, arguments: Dict[str, Any]) -> str:
    if tool_name == "set_gamescope_fps":
        return f"Set Gamescope FPS limit to {arguments.get('fps')} FPS"
    if tool_name == "set_gamescope_fsr":
        state = "Enable" if arguments.get("enabled") else "Disable"
        return f"{state} Gamescope FSR (sharpness: {arguments.get('sharpness')})"
    if tool_name == "set_gamescope_hdr":
        state = "Enable" if arguments.get("enabled") else "Disable"
        return f"{state} Gamescope HDR"
    if tool_name == "set_volume":
        return f"Set {arguments.get('target', 'master')} volume to {arguments.get('level_percent')}%"
    if tool_name == "capture_screen_context":
        return f"Capture 1 Gamescope frame for: {arguments.get('question', '')}"
    if tool_name == "web_research":
        return f"Web research query: {arguments.get('query', '')}"
    return f"Execute {tool_name}"


class ActionRouter:
    """Executes validated, permission-gated tool actions and manages confirmation cards."""

    def __init__(
        self,
        permissions: PermissionManager,
        audit_logger: AuditLogger,
        vision_callback: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        self.permissions = permissions
        self._audit = audit_logger
        self._vision_callback = vision_callback
        self._lock = threading.RLock()
        self._pending: Dict[str, Dict[str, Any]] = {}

    def set_vision_callback(self, callback: Callable[[str], Dict[str, Any]]) -> None:
        self._vision_callback = callback

    # ------------------------------------------------------------------
    # Confirmation Queue
    # ------------------------------------------------------------------

    def get_pending_actions(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._pending.values())

    def propose_action(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        source: str = "llm",
        user_prompt: str = "",
    ) -> Dict[str, Any]:
        """Queue an action if `require_confirmation` is True; else execute immediately."""
        if not isinstance(arguments, dict):
            return {"ok": False, "error": "Tool arguments must be a JSON object."}

        if self.permissions.is_enabled("require_confirmation"):
            action_id = uuid.uuid4().hex[:10]
            card = {
                "id": action_id,
                "tool_name": tool_name,
                "arguments": arguments,
                "summary": _summarize_action(tool_name, arguments),
                "source": source,
                "user_prompt": user_prompt,
                "created_at": time.time(),
            }
            with self._lock:
                self._pending[action_id] = card
            self._audit.log_event(
                category="action",
                action=f"queued:{tool_name}",
                status="pending",
                details={"action_id": action_id, "arguments": arguments, "source": source},
            )
            return {"ok": True, "queued": True, "pending_action": card}

        result = self.execute_tool(tool_name, arguments)
        return {
            "ok": result.get("ok", False),
            "queued": False,
            "tool_name": tool_name,
            "arguments": arguments,
            "result": result,
        }

    def approve_action(self, action_id: str) -> Dict[str, Any]:
        with self._lock:
            card = self._pending.pop(action_id, None)
        if not card:
            return {"ok": False, "error": f"Pending action '{action_id}' not found."}
        self._audit.log_event(
            category="action",
            action=f"approved:{card['tool_name']}",
            status="allowed",
            details={"action_id": action_id, "arguments": card["arguments"]},
        )
        res = self.execute_tool(card["tool_name"], card["arguments"])
        if isinstance(res, dict):
            res.setdefault("tool_name", card["tool_name"])
            res.setdefault("arguments", card["arguments"])
            res.setdefault("user_prompt", card.get("user_prompt", ""))
        return res

    def reject_action(self, action_id: str) -> Dict[str, Any]:
        with self._lock:
            card = self._pending.pop(action_id, None)
        if not card:
            return {"ok": False, "error": f"Pending action '{action_id}' not found."}
        self._audit.log_event(
            category="action",
            action=f"rejected:{card['tool_name']}",
            status="rejected",
            details={"action_id": action_id, "arguments": card["arguments"]},
        )
        return {"ok": True, "rejected": True}

    def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch a validated tool call by name."""
        dispatch = {
            "set_gamescope_fps": lambda a: self.set_gamescope_fps(fps=a.get("fps")),
            "set_gamescope_fsr": lambda a: self.set_gamescope_fsr(
                enabled=a.get("enabled"), sharpness=a.get("sharpness")
            ),
            "set_gamescope_hdr": lambda a: self.set_gamescope_hdr(enabled=a.get("enabled")),
            "set_volume": lambda a: self.set_volume(
                target=a.get("target"), level_percent=a.get("level_percent")
            ),
            "capture_screen_context": lambda a: self.capture_screen_context(
                question=a.get("question", "")
            ),
            "web_research": lambda a: self.web_research(query=a.get("query", "")),
        }
        handler = dispatch.get(tool_name)
        if handler is None:
            self._audit.log_event(
                category="action",
                action=f"unknown_tool:{tool_name}",
                status="error",
                details={"arguments": arguments},
            )
            return {"ok": False, "error": f"Unknown tool: {tool_name}"}

        try:
            return handler(arguments)
        except PermissionDeniedError as exc:
            return {"ok": False, "denied": True, "error": str(exc)}
        except (ValueError, TypeError) as exc:
            self._audit.log_event(
                category="action",
                action=f"invalid_args:{tool_name}",
                status="error",
                details={"error": str(exc), "arguments": arguments},
            )
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Tool 1: set_gamescope_fps(fps: int)
    # ------------------------------------------------------------------

    @require_permission("gamescope_control")
    def set_gamescope_fps(self, fps: Any) -> Dict[str, Any]:
        if isinstance(fps, bool) or not isinstance(fps, int):
            raise ValueError("fps must be an integer between 15 and 240.")
        if fps < 15 or fps > 240:
            raise ValueError(f"fps={fps} is out of valid bounds (15..240).")

        cmd = [
            "busctl",
            "--user",
            "call",
            GAMESCOPE_BUS_SERVICE,
            GAMESCOPE_BUS_PATH,
            GAMESCOPE_BUS_IFACE,
            "SetFpsLimit",
            "u",
            str(fps),
        ]
        res = _run_cmd(cmd)
        self._audit.log_event(
            category="action",
            action="set_gamescope_fps",
            status="ok" if res["ok"] else "error",
            permission="gamescope_control",
            command=cmd,
            details={"fps": fps, "stderr": res["stderr"]},
        )
        return {"ok": res["ok"], "fps": fps, "command": cmd, "error": res["stderr"] or None}

    # ------------------------------------------------------------------
    # Tool 2: set_gamescope_fsr(enabled: bool, sharpness: int)
    # ------------------------------------------------------------------

    @require_permission("gamescope_control")
    def set_gamescope_fsr(self, enabled: Any, sharpness: Any) -> Dict[str, Any]:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean.")
        if isinstance(sharpness, bool) or not isinstance(sharpness, int):
            raise ValueError("sharpness must be an integer between 0 and 20.")
        if sharpness < 0 or sharpness > 20:
            raise ValueError(f"sharpness={sharpness} is out of valid bounds (0..20).")

        cmd = [
            "busctl",
            "--user",
            "call",
            GAMESCOPE_BUS_SERVICE,
            GAMESCOPE_BUS_PATH,
            GAMESCOPE_BUS_IFACE,
            "SetFsr",
            "bu",
            "true" if enabled else "false",
            str(sharpness),
        ]
        res = _run_cmd(cmd)
        self._audit.log_event(
            category="action",
            action="set_gamescope_fsr",
            status="ok" if res["ok"] else "error",
            permission="gamescope_control",
            command=cmd,
            details={"enabled": enabled, "sharpness": sharpness, "stderr": res["stderr"]},
        )
        return {
            "ok": res["ok"],
            "enabled": enabled,
            "sharpness": sharpness,
            "command": cmd,
            "error": res["stderr"] or None,
        }

    # ------------------------------------------------------------------
    # Tool 3: set_gamescope_hdr(enabled: bool)
    # ------------------------------------------------------------------

    @require_permission("gamescope_control")
    def set_gamescope_hdr(self, enabled: Any) -> Dict[str, Any]:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean.")

        cmd = [
            "busctl",
            "--user",
            "call",
            GAMESCOPE_BUS_SERVICE,
            GAMESCOPE_BUS_PATH,
            GAMESCOPE_BUS_IFACE,
            "SetHdrEnabled",
            "b",
            "true" if enabled else "false",
        ]
        res = _run_cmd(cmd)
        self._audit.log_event(
            category="action",
            action="set_gamescope_hdr",
            status="ok" if res["ok"] else "error",
            permission="gamescope_control",
            command=cmd,
            details={"enabled": enabled, "stderr": res["stderr"]},
        )
        return {"ok": res["ok"], "enabled": enabled, "command": cmd, "error": res["stderr"] or None}

    # ------------------------------------------------------------------
    # Tool 4: set_volume(target: "game" | "master", level_percent: int)
    # ------------------------------------------------------------------

    @require_permission("audio_control")
    def set_volume(self, target: Any, level_percent: Any) -> Dict[str, Any]:
        if target not in ("game", "master"):
            raise ValueError("target must be 'game' or 'master'.")
        if isinstance(level_percent, bool) or not isinstance(level_percent, int):
            raise ValueError("level_percent must be an integer between 0 and 100.")
        if level_percent < 0 or level_percent > 100:
            raise ValueError(f"level_percent={level_percent} is out of valid bounds (0..100).")

        scalar = f"{level_percent / 100.0:.2f}"
        sink = "@DEFAULT_AUDIO_SINK@"
        cmd = ["wpctl", "set-volume", sink, scalar]
        res = _run_cmd(cmd)
        self._audit.log_event(
            category="action",
            action="set_volume",
            status="ok" if res["ok"] else "error",
            permission="audio_control",
            command=cmd,
            details={"target": target, "level_percent": level_percent, "stderr": res["stderr"]},
        )
        return {
            "ok": res["ok"],
            "target": target,
            "level_percent": level_percent,
            "command": cmd,
            "error": res["stderr"] or None,
        }

    # ------------------------------------------------------------------
    # Tool 5: capture_screen_context(question: str)
    # ------------------------------------------------------------------

    @require_permission("screen_vision")
    def capture_screen_context(self, question: Any) -> Dict[str, Any]:
        q = str(question or "").strip()
        if not q:
            raise ValueError("question must be a non-empty string.")
        if len(q) > 400:
            raise ValueError("question exceeds 400 character limit.")

        if self._vision_callback is None:
            self._audit.log_event(
                category="vision",
                action="capture_screen_context",
                status="error",
                permission="screen_vision",
                details={"error": "Vision capture pipeline not attached"},
            )
            return {"ok": False, "error": "Vision capture pipeline not initialized."}

        return self._vision_callback(q)

    # ------------------------------------------------------------------
    # Tool 6: web_research(query: str)
    # ------------------------------------------------------------------

    @require_permission("internet_research")
    def web_research(self, query: Any) -> Dict[str, Any]:
        q = str(query or "").strip()
        if not q:
            raise ValueError("query must be a non-empty string.")
        if len(q) > 250:
            raise ValueError("query exceeds 250 character limit.")

        encoded = urllib.parse.urlencode(
            {
                "q": q,
                "format": "json",
                "no_html": "1",
                "skip_disambig": "1",
            }
        )
        url = f"https://api.duckduckgo.com/?{encoded}"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "gAIben-Decky-Plugin/0.1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=8, context=build_ssl_context()) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            abstract = (data.get("AbstractText") or "").strip()
            heading = (data.get("Heading") or "").strip()
            source_url = (data.get("AbstractURL") or "").strip()
            related = []
            for topic in (data.get("RelatedTopics") or [])[:3]:
                if isinstance(topic, dict) and topic.get("Text"):
                    related.append(str(topic["Text"]))
            summary = abstract or (related[0] if related else "No concise instant answer found.")
            self._audit.log_event(
                category="action",
                action="web_research",
                status="ok",
                permission="internet_research",
                details={"query": q, "heading": heading, "source_url": source_url},
            )
            return {
                "ok": True,
                "query": q,
                "heading": heading,
                "summary": summary,
                "related": related,
                "source_url": source_url,
            }
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError) as exc:
            self._audit.log_event(
                category="action",
                action="web_research",
                status="error",
                permission="internet_research",
                details={"query": q, "error": str(exc)},
            )
            return {"ok": False, "error": f"Web research failed: {exc}"}

    # ------------------------------------------------------------------
    # Telemetry & Proactive Suggestions (Gated by system_telemetry)
    # ------------------------------------------------------------------

    def _detect_active_steam_appid(self) -> Optional[str]:
        """Best-effort detection of the running Steam AppID from /proc/*/environ."""
        env_appid = os.environ.get("SteamAppId") or os.environ.get("STEAM_COMPAT_APP_ID")
        if env_appid and env_appid.isdigit() and env_appid != "0":
            return env_appid

        for env_path in glob.glob("/proc/[0-9]*/environ"):
            try:
                with open(env_path, "rb") as f:
                    raw = f.read(16384)
                for entry in raw.split(b"\x00"):
                    if entry.startswith(b"SteamAppId="):
                        val = entry.split(b"=", 1)[1].decode("utf-8", errors="ignore").strip()
                        if val.isdigit() and val != "0":
                            return val
            except OSError:
                continue
        return None

    def _read_temps_celsius(self) -> Dict[str, Optional[float]]:
        temps: List[float] = []
        for path in glob.glob("/sys/class/hwmon/hwmon*/temp*_input"):
            val = _read_first_int(path)
            if val is not None and 1000 < val < 130000:
                temps.append(round(val / 1000.0, 1))
        if not temps:
            for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
                val = _read_first_int(path)
                if val is not None and 1000 < val < 130000:
                    temps.append(round(val / 1000.0, 1))
        return {
            "max_temp_c": max(temps) if temps else None,
            "sensor_count": len(temps),
        }

    def _read_battery_info(self) -> Dict[str, Any]:
        bat_dirs = sorted(glob.glob("/sys/class/power_supply/BAT*"))
        if not bat_dirs:
            return {"present": False, "percent": None, "status": "AC", "power_watts": None}
        bdir = bat_dirs[0]
        cap = _read_first_int(os.path.join(bdir, "capacity"))
        power_uw = _read_first_int(os.path.join(bdir, "power_now"))
        status = "Unknown"
        try:
            with open(os.path.join(bdir, "status"), "r", encoding="utf-8") as f:
                status = f.read().strip()
        except OSError:
            pass
        return {
            "present": True,
            "percent": cap,
            "status": status,
            "power_watts": round(power_uw / 1_000_000.0, 1) if power_uw else None,
        }

    @require_permission("system_telemetry")
    def get_telemetry_and_suggestions(self, is_handheld: bool = True) -> Dict[str, Any]:
        """Read active Steam AppID, thermal/battery stats, and build one-tap suggestions."""
        appid = self._detect_active_steam_appid()
        thermals = self._read_temps_celsius()
        battery = self._read_battery_info()

        suggestions: List[Dict[str, Any]] = []

        if battery["present"] and battery["percent"] is not None:
            if battery["status"] == "Discharging" and battery["percent"] <= 35:
                suggestions.append(
                    {
                        "id": "low-battery-40fps",
                        "title": f"Battery at {battery['percent']}% — Cap at 40 FPS",
                        "reason": "Capping frame rate to 40 FPS extends handheld battery life while keeping smooth pacing.",
                        "tool_name": "set_gamescope_fps",
                        "arguments": {"fps": 40},
                    }
                )
            elif battery["status"] == "Discharging":
                suggestions.append(
                    {
                        "id": "handheld-45fps",
                        "title": "Balanced Handheld Pacing (45 FPS)",
                        "reason": "Smooth 45 FPS cap reduces APU heat and fan noise on battery.",
                        "tool_name": "set_gamescope_fps",
                        "arguments": {"fps": 45},
                    }
                )

        max_temp = thermals.get("max_temp_c")
        if max_temp is not None and max_temp >= 82.0:
            suggestions.append(
                {
                    "id": "thermal-fsr",
                    "title": f"High Temp ({max_temp}°C) — Enable FSR",
                    "reason": "Enabling Gamescope FSR lowers GPU render load and cools down the APU.",
                    "tool_name": "set_gamescope_fsr",
                    "arguments": {"enabled": True, "sharpness": 5},
                }
            )

        if not is_handheld or (battery["present"] and battery["status"] != "Discharging"):
            suggestions.append(
                {
                    "id": "ac-60fps",
                    "title": "Docked / AC Power — 60 FPS Cap",
                    "reason": "Set Gamescope frame limit to 60 FPS for responsive docked gameplay.",
                    "tool_name": "set_gamescope_fps",
                    "arguments": {"fps": 60},
                }
            )

        suggestions.append(
            {
                "id": "fsr-crisp",
                "title": "Enable Gamescope FSR (Sharpness 5)",
                "reason": "Boost frame rate on demanding titles with balanced FSR sharpening.",
                "tool_name": "set_gamescope_fsr",
                "arguments": {"enabled": True, "sharpness": 5},
            }
        )

        self._audit.log_event(
            category="system",
            action="read_telemetry_and_suggestions",
            status="ok",
            permission="system_telemetry",
            details={"appid": appid, "max_temp_c": max_temp, "battery": battery["percent"]},
        )
        return {
            "ok": True,
            "telemetry": {
                "active_app_id": appid,
                "max_temp_c": max_temp,
                "battery": battery,
            },
            "suggestions": suggestions,
        }
