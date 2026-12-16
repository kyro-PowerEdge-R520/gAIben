"""Backend-enforced deny-by-default permission manager for gAIben.

Persists `permissions.json` inside `DECKY_PLUGIN_SETTINGS_DIR`. Every capability
flag defaults to `false` (`require_confirmation` defaults to `true`). All tool
handlers, audio/mic operations, D-Bus actions, vision captures, and network
requests MUST pass through `@require_permission(...)` or `check_permission(...)`.
"""

from __future__ import annotations

import functools
import inspect
import json
import os
import threading
from typing import Any, Callable, Dict, Optional

from py_modules.audit import AuditLogger


DEFAULT_PERMISSIONS: Dict[str, bool] = {
    "mic_access": False,
    "wake_word_listening": False,
    "tts_output": False,
    "screen_vision": False,
    "gamescope_control": False,
    "audio_control": False,
    "system_telemetry": False,
    "internet_research": False,
    "cloud_llm": False,
    "require_confirmation": True,
}


class PermissionDeniedError(PermissionError):
    """Raised when a backend action is blocked by permissions.json."""

    def __init__(self, permission: str, action: str = "") -> None:
        self.permission = permission
        self.action = action
        msg = f"Permission '{permission}' is disabled"
        if action:
            msg += f" (blocked action: {action})"
        super().__init__(msg)


class PermissionManager:
    """Manages deny-by-default permissions.json with audit logging."""

    def __init__(self, settings_dir: str, audit_logger: Optional[AuditLogger] = None) -> None:
        self._settings_dir = settings_dir
        self._path = os.path.join(settings_dir, "permissions.json")
        self._audit = audit_logger
        self._lock = threading.RLock()
        os.makedirs(self._settings_dir, exist_ok=True)
        self._permissions: Dict[str, bool] = dict(DEFAULT_PERMISSIONS)
        self._load()

    @property
    def path(self) -> str:
        return self._path

    def _load(self) -> None:
        with self._lock:
            merged = dict(DEFAULT_PERMISSIONS)
            if os.path.isfile(self._path):
                try:
                    with open(self._path, "r", encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, dict):
                        for key in DEFAULT_PERMISSIONS:
                            if key in raw and isinstance(raw[key], bool):
                                merged[key] = raw[key]
                except (OSError, json.JSONDecodeError):
                    pass
            # Enforce invariant: wake_word_listening requires mic_access
            if not merged["mic_access"]:
                merged["wake_word_listening"] = False
            self._permissions = merged
            self._save_unlocked()

    def _save_unlocked(self) -> None:
        try:
            os.makedirs(self._settings_dir, exist_ok=True)
            tmp_path = f"{self._path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._permissions, f, indent=2)
            os.replace(tmp_path, self._path)
        except OSError:
            pass

    def get_all(self) -> Dict[str, bool]:
        with self._lock:
            return dict(self._permissions)

    def is_enabled(self, key: str) -> bool:
        with self._lock:
            if key == "wake_word_listening":
                return bool(self._permissions.get("mic_access", False)) and bool(
                    self._permissions.get("wake_word_listening", False)
                )
            return bool(self._permissions.get(key, False))

    def set_permission(self, key: str, value: bool) -> Dict[str, bool]:
        if key not in DEFAULT_PERMISSIONS:
            raise ValueError(f"Unknown permission key: {key}")
        bool_val = bool(value)
        with self._lock:
            # Enabling wake_word_listening requires mic_access to already be true
            if key == "wake_word_listening" and bool_val and not self._permissions.get("mic_access", False):
                if self._audit:
                    self._audit.log_event(
                        category="permission",
                        action="set_permission:wake_word_listening",
                        status="denied",
                        permission="mic_access",
                        details={"reason": "wake_word_listening requires mic_access to be enabled first"},
                    )
                raise PermissionDeniedError("mic_access", "enable wake_word_listening")

            self._permissions[key] = bool_val
            # Disabling mic_access automatically disables wake_word_listening
            if key == "mic_access" and not bool_val:
                self._permissions["wake_word_listening"] = False

            self._save_unlocked()
            snapshot = dict(self._permissions)

        if self._audit:
            self._audit.log_event(
                category="permission",
                action=f"permission_updated:{key}",
                status="allowed",
                permission=key,
                details={"value": bool_val},
            )
        return snapshot

    def reset_all(self) -> Dict[str, bool]:
        """Reset all permissions back to deny-by-default (`require_confirmation=True`)."""
        with self._lock:
            self._permissions = dict(DEFAULT_PERMISSIONS)
            self._save_unlocked()
            snapshot = dict(self._permissions)
        if self._audit:
            self._audit.log_event(
                category="permission",
                action="permissions_reset_defaults",
                status="ok",
                details={"permissions": snapshot},
            )
        return snapshot

    def enforce(self, *required_permissions: str, action_name: str = "") -> None:
        """Check all required permissions; log allowed or denied to AuditLogger."""
        for perm in required_permissions:
            if not self.is_enabled(perm):
                if self._audit:
                    self._audit.log_event(
                        category="permission",
                        action=action_name or f"require:{perm}",
                        status="denied",
                        permission=perm,
                        details={"required": list(required_permissions)},
                    )
                raise PermissionDeniedError(perm, action_name)

        if self._audit:
            self._audit.log_event(
                category="permission",
                action=action_name or f"require:{','.join(required_permissions)}",
                status="allowed",
                permission=",".join(required_permissions),
                details={"required": list(required_permissions)},
            )


def require_permission(*required_permissions: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator enforcing backend permissions on methods of objects holding `.permissions`.

    Supports both synchronous and asynchronous methods. Looks for
    `self.permissions` (a `PermissionManager` instance) on the bound instance.
    """

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        action_name = func.__name__

        if inspect.iscoroutinefunction(func):
            @functools.wraps(func)
            async def async_wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
                pm: Optional[PermissionManager] = getattr(self, "permissions", None)
                if pm is None:
                    raise PermissionDeniedError(
                        ",".join(required_permissions),
                        f"{action_name} (no PermissionManager attached)",
                    )
                pm.enforce(*required_permissions, action_name=action_name)
                return await func(self, *args, **kwargs)

            return async_wrapper

        @functools.wraps(func)
        def sync_wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            pm: Optional[PermissionManager] = getattr(self, "permissions", None)
            if pm is None:
                raise PermissionDeniedError(
                    ",".join(required_permissions),
                    f"{action_name} (no PermissionManager attached)",
                )
            pm.enforce(*required_permissions, action_name=action_name)
            return func(self, *args, **kwargs)

        return sync_wrapper

    return decorator
