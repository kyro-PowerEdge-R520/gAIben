"""On-demand single-frame Gamescope screen vision capture for gAIben.

Grabs exactly 1 frame from the `gamescope` PipeWire video node via GStreamer
(`gst-launch-1.0 pipewiresrc num-buffers=1 ...`) and immediately releases the
stream. Strictly gated by `@require_permission("screen_vision")`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Any, Dict

from py_modules.audit import AuditLogger
from py_modules.env_utils import clean_subprocess_env
from py_modules.permissions import PermissionManager, require_permission


class VisionCapture:
    """Zero-hook on-demand single-frame Gamescope PipeWire frame grabber."""

    def __init__(self, permissions: PermissionManager, audit_logger: AuditLogger) -> None:
        self.permissions = permissions
        self._audit = audit_logger

    @require_permission("screen_vision")
    def capture_single_frame(self, question: str) -> Dict[str, Any]:
        """Capture 1 PNG frame from the Gamescope PipeWire video node and release immediately."""
        gst_bin = shutil.which("gst-launch-1.0")
        if not gst_bin:
            self._audit.log_event(
                category="vision",
                action="capture_single_frame",
                status="error",
                permission="screen_vision",
                details={"question": question[:120], "error": "gst-launch-1.0 not installed"},
            )
            return {
                "ok": False,
                "error": "gst-launch-1.0 (GStreamer) is not installed on this system.",
            }

        fd, png_path = tempfile.mkstemp(prefix="gaiben_frame_", suffix=".png")
        os.close(fd)

        cmd = [
            gst_bin,
            "-q",
            "pipewiresrc",
            "num-buffers=1",
            "!",
            "videoconvert",
            "!",
            "pngenc",
            "!",
            "filesink",
            f"location={png_path}",
        ]

        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
                shell=False,
                env=clean_subprocess_env(),
            )
            size_bytes = os.path.getsize(png_path) if os.path.isfile(png_path) else 0
            ok = res.returncode == 0 and size_bytes > 0

            self._audit.log_event(
                category="vision",
                action="capture_single_frame",
                status="ok" if ok else "error",
                permission="screen_vision",
                command=cmd,
                details={
                    "question": question[:140],
                    "frame_bytes": size_bytes,
                    "stream_released": True,
                    "stderr": res.stderr.strip()[:200] if not ok else "",
                },
            )
            if not ok:
                return {
                    "ok": False,
                    "error": res.stderr.strip() or "Failed to capture frame from Gamescope PipeWire node.",
                }
            return {
                "ok": True,
                "question": question,
                "frame_bytes": size_bytes,
                "note": "Captured 1 frame from Gamescope PipeWire stream and released immediately.",
            }
        except (OSError, subprocess.SubprocessError) as exc:
            self._audit.log_event(
                category="vision",
                action="capture_single_frame",
                status="error",
                permission="screen_vision",
                command=cmd,
                details={"question": question[:140], "error": str(exc)},
            )
            return {"ok": False, "error": str(exc)}
        finally:
            try:
                if os.path.exists(png_path):
                    os.remove(png_path)
            except OSError:
                pass
