"""Local Push-to-Talk, Wake-Word Detection, and Whisper.cpp STT pipeline for gAIben.

Constraints enforced:
- 100% local audio capture (`pw-record`) and transcription (`whisper-cli`).
- Wake-word listening requires BOTH `mic_access` AND `wake_word_listening`.
- Push-to-talk requires `mic_access`.
- Game audio ducking via `wpctl` is gated by `audio_control`.
- Supports all 6 toggleable wake words with fuzzy/phonetic normalization for
  "GabeN" / "Gabe N" / "Gaben":
    1. Hey Steam
    2. Steam
    3. Computer
    4. Hey GabeN
    5. Hey Gabe
    6. Gabe
- Runs wake-word listening on a single low-priority background thread (`Nice=15`).
"""

from __future__ import annotations

import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
from typing import Any, Callable, Dict, List, Optional, Tuple

from py_modules.audit import AuditLogger
from py_modules.env_utils import clean_subprocess_env
from py_modules.logger import get_logger, log_subprocess
from py_modules.permissions import (
    PermissionDeniedError,
    PermissionManager,
    require_permission,
)
from py_modules.setup_manager import SetupManager
from py_modules.tts_pipeline import duck_audio_if_permitted


WAKE_WORDS: List[str] = [
    "Hey Steam",
    "Steam",
    "Computer",
    "Hey GabeN",
    "Hey Gabe",
    "Gabe",
]

DEFAULT_WAKE_WORD_CONFIG: Dict[str, bool] = {
    "Hey Steam": True,
    "Steam": False,
    "Computer": False,
    "Hey GabeN": True,
    "Hey Gabe": True,
    "Gabe": False,
}

# Phonetic / fuzzy normalization variants for each canonical wake word
_WAKE_VARIANTS: Dict[str, List[str]] = {
    "Hey Steam": ["hey steam", "hey steem", "a steam"],
    "Steam": ["steam", "steem"],
    "Computer": ["computer", "komputer"],
    "Hey GabeN": ["hey gaben", "hey gabe n", "hey gayben", "hey gaybin", "hey gabin", "hey gabe newell"],
    "Hey Gabe": ["hey gabe", "hey gayb", "a gabe"],
    "Gabe": ["gabe", "gaben", "gabe n", "gayben", "gabin"],
}


def normalize_transcript(text: str) -> str:
    """Lowercase, strip punctuation, and collapse whitespace for wake-word matching."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", text or "").lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def match_wake_word(transcript: str, enabled_map: Dict[str, bool]) -> Tuple[Optional[str], str]:
    """Match an enabled wake word in `transcript` using fuzzy/phonetic normalization.

    Returns `(matched_canonical_wake_word, remaining_command_text)`.
    Checks longer phrases first (e.g., "Hey GabeN" before "Gabe").
    """
    norm = normalize_transcript(transcript)
    if not norm:
        return (None, "")

    ordered_keys = sorted(WAKE_WORDS, key=lambda w: len(w), reverse=True)
    for canonical in ordered_keys:
        if not enabled_map.get(canonical, False):
            continue
        variants = sorted(_WAKE_VARIANTS.get(canonical, [normalize_transcript(canonical)]), key=len, reverse=True)
        for variant in variants:
            pattern = re.compile(rf"(?:^|\b){re.escape(variant)}(?:\b|$)")
            m = pattern.search(norm)
            if m:
                remainder = norm[m.end() :].strip()
                return (canonical, remainder)
    return (None, "")


def wav_rms_energy(wav_path: str) -> float:
    """Compute lightweight RMS audio energy (0..32768) for local VAD gating."""
    try:
        with wave.open(wav_path, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            if not frames or wf.getsampwidth() != 2:
                return 0.0
            count = len(frames) // 2
            samples = struct.unpack(f"<{count}h", frames)
            if not samples:
                return 0.0
            mean_sq = sum(s * s for s in samples) / count
            return math.sqrt(mean_sq)
    except (OSError, wave.Error, struct.error):
        return 0.0


def _nice_child() -> None:
    try:
        os.nice(15)
    except OSError:
        pass


class VoicePipeline:
    """Local Push-to-Talk (`evdev` + QAM) and Wake-Word + `whisper.cpp` STT pipeline."""

    def __init__(
        self,
        permissions: PermissionManager,
        setup_manager: SetupManager,
        audit_logger: AuditLogger,
        on_transcript: Optional[Callable[[str, str], Dict[str, Any]]] = None,
    ) -> None:
        self.permissions = permissions
        self._setup = setup_manager
        self._audit = audit_logger
        self._on_transcript = on_transcript

        self._lock = threading.RLock()
        self._wake_config: Dict[str, bool] = dict(DEFAULT_WAKE_WORD_CONFIG)
        self._ptt_chord: str = "Steam + L4"
        self._recording: bool = False
        self._last_transcript: str = ""
        self._last_reply: str = ""
        self._last_wake_word: str = ""

        self._stop_wake = threading.Event()
        self._wake_thread: Optional[threading.Thread] = None
        self._stop_evdev = threading.Event()
        self._evdev_thread: Optional[threading.Thread] = None

    def set_transcript_callback(self, cb: Callable[[str, str], Dict[str, Any]]) -> None:
        self._on_transcript = cb

    def get_wake_words(self) -> Dict[str, bool]:
        with self._lock:
            return dict(self._wake_config)

    def set_wake_word(self, word: str, enabled: bool) -> Dict[str, bool]:
        if word not in WAKE_WORDS:
            raise ValueError(f"Unsupported wake word: {word}")
        with self._lock:
            self._wake_config[word] = bool(enabled)
            snapshot = dict(self._wake_config)
        self._audit.log_event(
            category="voice",
            action=f"wake_word_toggled:{word}",
            status="ok",
            details={"enabled": bool(enabled)},
        )
        return snapshot

    def load_wake_words(self, saved: Optional[Dict[str, bool]]) -> None:
        if not isinstance(saved, dict):
            return
        legacy_map = {"Hey, Steam": "Hey Steam", "Hey, GabeN": "Hey GabeN", "Hey, Gabe": "Hey Gabe"}
        normalized: Dict[str, bool] = {}
        for k, v in saved.items():
            if isinstance(v, bool):
                normalized[legacy_map.get(k, k)] = v
        with self._lock:
            for w in WAKE_WORDS:
                if w in normalized:
                    self._wake_config[w] = normalized[w]

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "recording": self._recording,
                "wake_listener_running": bool(self._wake_thread and self._wake_thread.is_alive()),
                "evdev_listener_running": bool(self._evdev_thread and self._evdev_thread.is_alive()),
                "ptt_chord": self._ptt_chord,
                "wake_words": dict(self._wake_config),
                "last_transcript": self._last_transcript,
                "last_reply": self._last_reply,
                "last_wake_word": self._last_wake_word,
                "pw_record_available": bool(shutil.which("pw-record")),
                "whisper_installed": bool(self._setup.find_binary("whisper-cli")),
            }

    def set_last_interaction(self, transcript: str, reply: str, wake_word: str = "") -> None:
        with self._lock:
            if transcript:
                self._last_transcript = transcript
            if reply:
                self._last_reply = reply
            if wake_word:
                self._last_wake_word = wake_word

    # ------------------------------------------------------------------
    # Audio Recording & Local Whisper.cpp Transcription
    # ------------------------------------------------------------------

    @require_permission("mic_access")
    def record_wav(self, duration_seconds: float = 4.0) -> Optional[str]:
        """Record 16 kHz mono WAV locally via `pw-record`."""
        pw_record = shutil.which("pw-record")
        if not pw_record:
            return None
        fd, wav_path = tempfile.mkstemp(prefix="gaiben_mic_", suffix=".wav")
        os.close(fd)
        cmd = [
            pw_record,
            "--rate",
            "16000",
            "--channels",
            "1",
            "--format",
            "s16",
            wav_path,
        ]
        rec_env = clean_subprocess_env(runtime_dir=self._setup._runtime_dir)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                env=rec_env,
                preexec_fn=_nice_child,
            )
            time.sleep(max(0.5, min(duration_seconds, 12.0)))
            proc.terminate()
            try:
                out, err = proc.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate(timeout=2)
            log_subprocess(
                tag="pw_record",
                cmd=cmd,
                env=rec_env,
                returncode=proc.returncode,
                stdout=out or "",
                stderr=err or "",
            )
            return wav_path if os.path.isfile(wav_path) and os.path.getsize(wav_path) > 44 else None
        except OSError as exc:
            get_logger().error("pw-record failed to launch: %s", exc)
            return None

    @require_permission("mic_access")
    def transcribe_wav(self, wav_path: str) -> str:
        """Transcribe a local WAV file via `whisper-cli` (`shell=False`, `Nice=15`)."""
        whisper_bin = self._setup.find_binary("whisper-cli")
        stt_model = os.path.join(self._setup._runtime_dir, "models", "ggml-tiny.en-q5_1.bin")
        get_logger().info(
            "STT transcribe_wav | whisper_bin=%s | stt_model=%s (exists=%s) | wav=%s",
            whisper_bin,
            stt_model,
            os.path.isfile(stt_model),
            wav_path,
        )
        if not whisper_bin or not os.path.isfile(stt_model):
            return ""
        cmd = [
            whisper_bin,
            "-m",
            stt_model,
            "-f",
            wav_path,
            "--no-timestamps",
            "-t",
            "2",
        ]
        stt_env = clean_subprocess_env()
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                shell=False,
                env=stt_env,
                preexec_fn=_nice_child,
            )
            log_subprocess(
                tag="whisper_cli",
                cmd=cmd,
                env=stt_env,
                returncode=res.returncode,
                stdout=res.stdout or "",
                stderr=res.stderr or "",
            )
            if res.returncode != 0:
                return ""
            return " ".join(line.strip() for line in res.stdout.splitlines() if line.strip()).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            get_logger().error("whisper-cli execution failed: %s", exc)
            return ""

    @require_permission("mic_access")
    def trigger_push_to_talk(self, duration_seconds: float = 4.5) -> Dict[str, Any]:
        """Record a single voice command via Push-to-Talk, transcribe, and route to LLM."""
        if not shutil.which("pw-record"):
            return {"ok": False, "error": "pw-record (PipeWire) not found on this system."}
        if not self._setup.find_binary("whisper-cli"):
            return {
                "ok": False,
                "error": "whisper-cli not installed. On Arch/CachyOS run: sudo pacman -S whisper-cpp ggml-vulkan",
            }

        with self._lock:
            if self._recording:
                return {"ok": False, "error": "Already recording a voice command."}
            self._recording = True

        wav_path: Optional[str] = None
        try:
            with duck_audio_if_permitted(self.permissions, self._audit):
                wav_path = self.record_wav(duration_seconds=duration_seconds)

            if not wav_path:
                return {"ok": False, "error": "No audio captured from microphone."}

            transcript = self.transcribe_wav(wav_path)
            self._audit.log_event(
                category="voice",
                action="ptt_transcribed",
                status="ok" if transcript else "empty",
                permission="mic_access",
                details={"transcript": transcript[:200]},
            )
            if not transcript:
                return {"ok": False, "error": "Could not hear speech. Please try again."}

            with self._lock:
                self._last_transcript = transcript

            if self._on_transcript:
                result = self._on_transcript(transcript, "push_to_talk")
                with self._lock:
                    if result.get("reply"):
                        self._last_reply = str(result["reply"])
                return {"ok": True, "transcript": transcript, "response": result}
            return {"ok": True, "transcript": transcript}
        finally:
            with self._lock:
                self._recording = False
            if wav_path and os.path.exists(wav_path):
                try:
                    os.remove(wav_path)
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Background Local Wake-Word Thread & Optional evdev Controller Chord
    # ------------------------------------------------------------------

    def sync_background_listeners(self) -> None:
        """Start or stop wake-word and evdev listeners based on current permissions."""
        can_wake = (
            self.permissions.is_enabled("mic_access")
            and self.permissions.is_enabled("wake_word_listening")
        )
        if can_wake:
            self._start_wake_listener()
        else:
            self._stop_wake_listener()

        if self.permissions.is_enabled("mic_access"):
            self._start_evdev_listener()
        else:
            self._stop_evdev_listener()

    def _start_wake_listener(self) -> None:
        with self._lock:
            if self._wake_thread and self._wake_thread.is_alive():
                return
            self._stop_wake.clear()
            self._wake_thread = threading.Thread(
                target=self._wake_loop,
                daemon=True,
                name="gaiben-local-wakeword",
            )
            self._wake_thread.start()

    def _stop_wake_listener(self) -> None:
        self._stop_wake.set()

    def _wake_loop(self) -> None:
        """Single low-priority local VAD + whisper.cpp tiny wake-word loop."""
        try:
            os.nice(15)
        except OSError:
            pass

        while not self._stop_wake.is_set():
            if not (
                self.permissions.is_enabled("mic_access")
                and self.permissions.is_enabled("wake_word_listening")
            ):
                break
            if not shutil.which("pw-record") or not self._setup.find_binary("whisper-cli"):
                self._stop_wake.wait(5.0)
                continue

            wav_path: Optional[str] = None
            try:
                wav_path = self.record_wav(duration_seconds=2.0)
                if not wav_path:
                    self._stop_wake.wait(1.0)
                    continue
                # Lightweight local VAD gate: skip whisper if silent
                if wav_rms_energy(wav_path) < 250.0:
                    continue

                snippet = self.transcribe_wav(wav_path)
                if not snippet:
                    continue

                matched, remainder = match_wake_word(snippet, self.get_wake_words())
                if not matched:
                    continue

                self._audit.log_event(
                    category="voice",
                    action="wake_word_detected",
                    status="ok",
                    permission="mic_access,wake_word_listening",
                    details={"wake_word": matched, "raw_snippet": snippet[:120]},
                )
                with self._lock:
                    self._last_wake_word = matched

                command_text = remainder
                if not command_text:
                    # Duck game audio (if permitted) and record the follow-up command
                    with duck_audio_if_permitted(self.permissions, self._audit):
                        cmd_wav = self.record_wav(duration_seconds=4.0)
                    if cmd_wav:
                        try:
                            command_text = self.transcribe_wav(cmd_wav)
                        finally:
                            try:
                                os.remove(cmd_wav)
                            except OSError:
                                pass

                if command_text and self._on_transcript:
                    with self._lock:
                        self._last_transcript = command_text
                    res = self._on_transcript(command_text, f"wake_word:{matched}")
                    with self._lock:
                        if res.get("reply"):
                            self._last_reply = str(res["reply"])
            except PermissionDeniedError:
                break
            except Exception:
                self._stop_wake.wait(2.0)
            finally:
                if wav_path and os.path.exists(wav_path):
                    try:
                        os.remove(wav_path)
                    except OSError:
                        pass

    def _start_evdev_listener(self) -> None:
        with self._lock:
            if self._evdev_thread and self._evdev_thread.is_alive():
                return
            self._stop_evdev.clear()
            self._evdev_thread = threading.Thread(
                target=self._evdev_loop,
                daemon=True,
                name="gaiben-evdev-ptt",
            )
            self._evdev_thread.start()

    def _stop_evdev_listener(self) -> None:
        self._stop_evdev.set()

    def _evdev_loop(self) -> None:
        """Optional Linux evdev controller chord listener (e.g., Steam + L4)."""
        try:
            import evdev  # type: ignore
            from select import select
        except ImportError:
            return

        try:
            devices = [evdev.InputDevice(p) for p in evdev.list_devices()]
        except OSError:
            return
        if not devices:
            return

        pressed: set[int] = set()
        # Standard Linux gamepad codes: BTN_MODE (316 = Steam) + BTN_TRIGGER_HAPPY1 (704 = L4)
        chord_codes = {316, 704}
        try:
            while not self._stop_evdev.is_set():
                if not self.permissions.is_enabled("mic_access"):
                    break
                r, _, _ = select(devices, [], [], 1.0)
                for dev in r:
                    try:
                        for event in dev.read():
                            if event.type != evdev.ecodes.EV_KEY:
                                continue
                            if event.value == 1:
                                pressed.add(event.code)
                                if chord_codes.issubset(pressed):
                                    self.trigger_push_to_talk()
                            elif event.value == 0:
                                pressed.discard(event.code)
                    except OSError:
                        continue
        finally:
            for dev in devices:
                try:
                    dev.close()
                except OSError:
                    pass

    def shutdown(self) -> None:
        self._stop_wake.set()
        self._stop_evdev.set()
