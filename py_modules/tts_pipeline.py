"""Local Piper TTS speech synthesis pipeline for gAIben.

Strictly local: uses the `piper` binary + local `.onnx`/`.onnx.json` voice
models and plays audio via `pw-play`. Automatically uses a custom GabeN voice
model in `DECKY_PLUGIN_RUNTIME_DIR/voices/gaben/` when present, falling back to
the local male voice in `voices/default/`.

Gated by `@require_permission("tts_output")`. Optionally ducks game audio via
`wpctl` while speaking if `audio_control` is enabled.
"""

from __future__ import annotations

import array
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import wave
from contextlib import contextmanager
from typing import Any, Dict, Generator, Optional, Tuple

from py_modules.audit import AuditLogger
from py_modules.env_utils import clean_subprocess_env
from py_modules.logger import get_logger, log_subprocess
from py_modules.permissions import PermissionManager, require_permission
from py_modules.setup_manager import SetupManager


def normalize_for_speech(text: str) -> str:
    """Normalize brand/stylized casing for natural Piper TTS pronunciation."""
    return re.sub(r"\bgaiben\b", "Gaben", text or "", flags=re.IGNORECASE)


def postprocess_tts_wav(
    wav_path: str,
    lead_in_ms: int = 350,
    target_peak: int = 31129,
    max_gain: float = 4.0,
) -> Dict[str, Any]:
    """Peak-normalize a 16-bit PCM WAV (~95% full scale, capped gain) and prepend HDMI lead-in silence."""
    if not wav_path or not os.path.isfile(wav_path):
        return {"ok": False, "reason": "missing_file"}
    try:
        with wave.open(wav_path, "rb") as wf:
            params = wf.getparams()
            if params.sampwidth != 2:
                return {"ok": False, "reason": f"unsupported_sampwidth:{params.sampwidth}"}
            raw_frames = wf.readframes(params.nframes)
    except (OSError, wave.Error) as exc:
        get_logger().warning("WAV postprocess read failed (%s): %s", wav_path, exc)
        return {"ok": False, "reason": str(exc)}

    samples = array.array("h")
    samples.frombytes(raw_frames)
    if sys.byteorder == "big":
        samples.byteswap()

    peak = max((abs(s) for s in samples), default=0)
    gain = 1.0
    if peak > 0:
        gain = min(float(max_gain), float(target_peak) / float(peak))
        if abs(gain - 1.0) > 0.01:
            for i, s in enumerate(samples):
                scaled = int(round(s * gain))
                if scaled > 32767:
                    scaled = 32767
                elif scaled < -32768:
                    scaled = -32768
                samples[i] = scaled

    lead_frames = max(0, int(params.framerate * lead_in_ms / 1000))
    lead_samples = array.array("h", [0] * (lead_frames * params.nchannels))
    out_samples = lead_samples + samples
    if sys.byteorder == "big":
        out_samples.byteswap()

    tmp_path = f"{wav_path}.norm.tmp"
    try:
        with wave.open(tmp_path, "wb") as out_wf:
            out_wf.setnchannels(params.nchannels)
            out_wf.setsampwidth(params.sampwidth)
            out_wf.setframerate(params.framerate)
            out_wf.writeframes(out_samples.tobytes())
        os.replace(tmp_path, wav_path)
        return {
            "ok": True,
            "original_peak": peak,
            "gain": round(gain, 2),
            "lead_in_ms": lead_in_ms,
            "lead_frames": lead_frames,
        }
    except (OSError, wave.Error) as exc:
        get_logger().warning("WAV postprocess write failed (%s): %s", wav_path, exc)
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return {"ok": False, "reason": str(exc)}


def sanitize_piper_config(config_path: str) -> int:
    """Strip multi-codepoint keys (`len(key) != 1`) from `phoneme_id_map` in a Piper `.onnx.json`.

    Older Piper C++ binaries (e.g. 2023.11.14-2) abort with:
      `Phonemes must be one codepoint (phoneme id map)`
    when newer Hugging Face voice configs include multi-codepoint keys like `"aɪ"`.
    Returns the number of keys stripped.
    """
    if not config_path or not os.path.isfile(config_path):
        return 0
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        get_logger().warning("Could not parse Piper config %s: %s", config_path, exc)
        return 0

    if not isinstance(data, dict):
        return 0
    pmap = data.get("phoneme_id_map")
    if not isinstance(pmap, dict):
        return 0

    removed_keys = [k for k in pmap.keys() if not isinstance(k, str) or len(k) != 1]
    if not removed_keys:
        return 0

    data["phoneme_id_map"] = {
        k: v for k, v in pmap.items() if isinstance(k, str) and len(k) == 1
    }
    tmp_path = f"{config_path}.sanitized.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, config_path)
        get_logger().info(
            "Sanitized Piper config %s: stripped %d multi-codepoint phoneme_id_map keys (%r)",
            config_path,
            len(removed_keys),
            removed_keys[:12],
        )
        return len(removed_keys)
    except OSError as exc:
        get_logger().error("Failed to write sanitized Piper config %s: %s", config_path, exc)
        return 0


def _get_wpctl_volume() -> Optional[float]:
    if not shutil.which("wpctl"):
        return None
    try:
        res = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            shell=False,
            env=clean_subprocess_env(),
        )
        if res.returncode != 0:
            return None
        match = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", res.stdout)
        if match:
            return float(match.group(1))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return None


@contextmanager
def duck_audio_if_permitted(
    permissions: PermissionManager,
    audit_logger: AuditLogger,
    duck_factor: float = 0.35,
) -> Generator[None, None, None]:
    """Temporarily lower PipeWire sink volume if `audio_control` is enabled."""
    if not permissions.is_enabled("audio_control") or not shutil.which("wpctl"):
        yield
        return

    original = _get_wpctl_volume()
    if original is None:
        yield
        return

    ducked = max(0.05, round(original * duck_factor, 2))
    duck_cmd = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{ducked:.2f}"]
    restore_cmd = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{original:.2f}"]
    try:
        subprocess.run(duck_cmd, capture_output=True, timeout=2, check=False, shell=False, env=clean_subprocess_env())
        audit_logger.log_event(
            category="tts",
            action="audio_ducked",
            status="ok",
            permission="audio_control",
            command=duck_cmd,
            details={"original": original, "ducked": ducked},
        )
        yield
    finally:
        subprocess.run(restore_cmd, capture_output=True, timeout=2, check=False, shell=False, env=clean_subprocess_env())


class TTSPipeline:
    """Local Piper TTS engine with custom GabeN voice auto-detection."""

    def __init__(
        self,
        permissions: PermissionManager,
        setup_manager: SetupManager,
        audit_logger: AuditLogger,
    ) -> None:
        self.permissions = permissions
        self._setup = setup_manager
        self._audit = audit_logger
        self._speak_lock = threading.Lock()
        self._volume_percent: int = 100

    def get_volume_percent(self) -> int:
        return self._volume_percent

    def set_volume_percent(self, percent: int) -> int:
        clamped = max(0, min(150, int(percent)))
        self._volume_percent = clamped
        return clamped

    def resolve_voice(self) -> Tuple[Optional[str], Optional[str], str]:
        """Return (onnx_path, config_path, voice_label)."""
        gaben = self._setup.detect_custom_gaben_voice()
        if gaben["detected"]:
            return (gaben["onnx_path"], gaben["config_path"], "custom_gaben")
        fallback = self._setup.detect_fallback_voice()
        if fallback["detected"]:
            return (fallback["onnx_path"], fallback["config_path"], "local_fallback")
        return (None, None, "none")

    def get_status(self) -> Dict[str, Any]:
        piper_bin = self._setup.find_binary("piper")
        onnx_path, _, voice_label = self.resolve_voice()
        return {
            "piper_installed": bool(piper_bin),
            "pw_play_available": bool(shutil.which("pw-play")),
            "active_voice": voice_label,
            "voice_model_ready": bool(onnx_path),
            "gaben_voice": self._setup.detect_custom_gaben_voice(),
            "tts_permitted": self.permissions.is_enabled("tts_output"),
            "volume_percent": self._volume_percent,
        }

    @require_permission("tts_output")
    def speak(self, text: str) -> Dict[str, Any]:
        """Synthesize text locally with Piper and play via PipeWire (`pw-play`)."""
        clean_text = (text or "").strip()
        if not clean_text:
            return {"ok": False, "error": "Empty text cannot be spoken."}

        piper_bin = self._setup.find_binary("piper")
        if not piper_bin:
            return {
                "ok": False,
                "error": "Piper binary not found. Click 'Download Local Runtime & Selected Model' in Model Setup.",
            }

        onnx_path, config_path, voice_label = self.resolve_voice()
        if not onnx_path or not config_path:
            return {
                "ok": False,
                "error": (
                    f"Piper binary is ready, but no local .onnx + .onnx.json voice model was found in "
                    f"{self._setup.default_voice_dir} or {self._setup.gaben_voice_dir}. "
                    "Click 'Download Local Runtime & Selected Model' in Model Setup."
                ),
            }

        pw_play = shutil.which("pw-play")
        if not pw_play:
            return {"ok": False, "error": "pw-play (PipeWire) not found on system."}

        with self._speak_lock:
            sanitize_piper_config(config_path)
            fd, wav_path = tempfile.mkstemp(prefix="gaiben_tts_", suffix=".wav")
            os.close(fd)
            piper_dir = os.path.dirname(os.path.abspath(piper_bin))
            piper_env = clean_subprocess_env(runtime_dir=self._setup._runtime_dir)
            prev_ld = piper_env.get("LD_LIBRARY_PATH", "")
            piper_env["LD_LIBRARY_PATH"] = f"{piper_dir}:{prev_ld}" if prev_ld else piper_dir

            sibling_sos = []
            if os.path.isdir(piper_dir):
                sibling_sos = sorted(
                    f for f in os.listdir(piper_dir) if ".so" in f or f == "espeak-ng-data"
                )
            espeak_dir = os.path.join(piper_dir, "espeak-ng-data")
            get_logger().info(
                "TTS speak start | piper_bin=%s | piper_dir=%s | siblings=%r | espeak_dir=%s (exists=%s) | onnx=%s (%d bytes) | config=%s (%d bytes)",
                piper_bin,
                piper_dir,
                sibling_sos,
                espeak_dir,
                os.path.isdir(espeak_dir),
                onnx_path,
                os.path.getsize(onnx_path) if os.path.isfile(onnx_path) else -1,
                config_path,
                os.path.getsize(config_path) if os.path.isfile(config_path) else -1,
            )

            piper_cmd = [
                piper_bin,
                "--model",
                onnx_path,
                "--config",
                config_path,
                "--output_file",
                wav_path,
            ]
            if os.path.isdir(espeak_dir):
                piper_cmd.extend(["--espeak_data", espeak_dir])

            spoken_text = normalize_for_speech(clean_text)
            vol_scalar = max(0.0, min(1.5, self._volume_percent / 100.0))
            play_cmd = [pw_play, "--volume", f"{vol_scalar:.2f}", wav_path]
            try:
                synth = subprocess.run(
                    piper_cmd,
                    input=spoken_text,
                    text=True,
                    capture_output=True,
                    timeout=20,
                    check=False,
                    shell=False,
                    cwd=piper_dir,
                    env=piper_env,
                )
                log_subprocess(
                    tag="piper_synthesize",
                    cmd=piper_cmd,
                    cwd=piper_dir,
                    env=piper_env,
                    returncode=synth.returncode,
                    stdout=synth.stdout or "",
                    stderr=synth.stderr or "",
                )
                if synth.returncode != 0:
                    full_stderr = (synth.stderr or "").strip()
                    # Strip leading timestamp prefixes like "[2026-12-16 18:32:41.512] [piper] [error] "
                    clean_lines = [
                        re.sub(r"^(?:\[[^\]]+\]\s*)+", "", ln).strip()
                        for ln in full_stderr.splitlines()
                        if ln.strip()
                    ]
                    readable_err = " | ".join(clean_lines[-2:]) if clean_lines else f"exit code {synth.returncode}"
                    self._audit.log_event(
                        category="tts",
                        action="piper_synthesize",
                        status="error",
                        permission="tts_output",
                        command=piper_cmd,
                        details={
                            "voice": voice_label,
                            "returncode": synth.returncode,
                            "piper_dir": piper_dir,
                            "espeak_dir_exists": os.path.isdir(espeak_dir),
                            "stderr": full_stderr,
                        },
                    )
                    return {"ok": False, "error": f"Piper synthesis failed: {readable_err}"}

                norm_info = postprocess_tts_wav(wav_path, lead_in_ms=350)
                get_logger().info("TTS WAV postprocess: %r | volume=%.2f", norm_info, vol_scalar)

                play_env = clean_subprocess_env(runtime_dir=self._setup._runtime_dir)
                with duck_audio_if_permitted(self.permissions, self._audit):
                    play = subprocess.run(
                        play_cmd,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                        shell=False,
                        env=play_env,
                    )
                log_subprocess(
                    tag="pw_play",
                    cmd=play_cmd,
                    env=play_env,
                    returncode=play.returncode,
                    stdout=play.stdout or "",
                    stderr=play.stderr or "",
                )

                ok = play.returncode == 0
                self._audit.log_event(
                    category="tts",
                    action="tts_spoke",
                    status="ok" if ok else "error",
                    permission="tts_output",
                    command=play_cmd,
                    details={
                        "voice": voice_label,
                        "utterance_preview": clean_text[:140],
                        "stderr": play.stderr.strip()[:200] if not ok else "",
                    },
                )
                return {
                    "ok": ok,
                    "voice": voice_label,
                    "error": play.stderr.strip() if not ok else None,
                }
            except (OSError, subprocess.SubprocessError) as exc:
                self._audit.log_event(
                    category="tts",
                    action="tts_spoke",
                    status="error",
                    permission="tts_output",
                    details={"error": str(exc)},
                )
                return {"ok": False, "error": str(exc)}
            finally:
                try:
                    os.remove(wav_path)
                except OSError:
                    pass

    def test_voice(self) -> Dict[str, Any]:
        sample = "Hello. Hopefully it was worth the wait. Local voice synthesis is online."
        return self.speak(sample)
