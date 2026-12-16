"""Transparent first-run setup & model downloader for gAIben.

Downloads `llama-server`, `whisper.cpp` (`whisper-cli`), `piper`, a local
fallback Piper male voice, and GGUF models matching the 4 hardware modes into
`decky.DECKY_PLUGIN_RUNTIME_DIR` with progress tracking and SHA256 verification.

Never performs outbound network requests automatically on startup — downloads
only run when explicitly triggered by the user from the QAM.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import ssl
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

from py_modules.audit import AuditLogger
from py_modules.env_utils import build_ssl_context, clean_subprocess_env


@dataclass(frozen=True)
class DownloadableArtifact:
    id: str
    name: str
    category: str  # "binary" | "llm" | "stt_model" | "voice"
    tier: str      # "all" | "feather" | "portable" | "balanced" | "overdrive"
    url: str
    relative_path: str
    size_mb: int
    sha256: str = ""  # Optional pinned SHA256; always verified if non-empty
    archive_member: str = ""  # Member filename to extract if archive (.tar.gz/.zip)


# Curated local-first catalog matching the 4 hardware modes in SPEC.md.
# Users can also drop their own GGUF files into `runtime_dir/models/` or
# custom GabeN Piper voice files into `runtime_dir/voices/gaben/`.
ARTIFACT_CATALOG: List[DownloadableArtifact] = [
    # Binaries
    DownloadableArtifact(
        id="bin-llama-server",
        name="llama.cpp (llama-server x86_64)",
        category="binary",
        tier="all",
        url="https://github.com/ggml-org/llama.cpp/releases/latest/download/llama-b5000-bin-ubuntu-x64.zip",
        relative_path="bin/llama-server",
        size_mb=45,
        archive_member="llama-server",
    ),
    DownloadableArtifact(
        id="bin-whisper-cli",
        name="whisper.cpp (whisper-cli x86_64)",
        category="binary",
        tier="all",
        url="https://github.com/ggml-org/whisper.cpp/releases/latest/download/whisper-bin-x64.zip",
        relative_path="bin/whisper-cli",
        size_mb=12,
        archive_member="whisper-cli",
    ),
    DownloadableArtifact(
        id="bin-piper",
        name="Piper TTS (linux x86_64)",
        category="binary",
        tier="all",
        url="https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz",
        relative_path="bin/piper/piper",
        size_mb=24,
    ),
    # Local Whisper STT model (tiny.en for low-overhead handheld wake/STT)
    DownloadableArtifact(
        id="stt-whisper-tiny-en",
        name="Whisper tiny.en (GGML Q5_1)",
        category="stt_model",
        tier="all",
        url="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en-q5_1.bin",
        relative_path="models/ggml-tiny.en-q5_1.bin",
        size_mb=32,
    ),
    # Fallback local male Piper voice (en_US-ryan-medium)
    DownloadableArtifact(
        id="voice-fallback-onnx",
        name="Piper Fallback Voice (en_US-ryan-medium .onnx)",
        category="voice",
        tier="all",
        url="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx",
        relative_path="voices/default/en_US-ryan-medium.onnx",
        size_mb=63,
    ),
    DownloadableArtifact(
        id="voice-fallback-json",
        name="Piper Fallback Voice Config (.onnx.json)",
        category="voice",
        tier="all",
        url="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx.json",
        relative_path="voices/default/en_US-ryan-medium.onnx.json",
        size_mb=1,
    ),
    # Tier 1: Feather
    DownloadableArtifact(
        id="qwen3.5-2b-q4_k_m",
        name="Qwen 3.5 2B (Q4_K_M) — Feather",
        category="llm",
        tier="feather",
        url="https://huggingface.co/Qwen/Qwen3.5-2B-Instruct-GGUF/resolve/main/qwen3.5-2b-instruct-q4_k_m.gguf",
        relative_path="models/qwen3.5-2b-instruct-q4_k_m.gguf",
        size_mb=1350,
    ),
    # Tier 2: Portable
    DownloadableArtifact(
        id="gemma4-e2b-q4_0",
        name="Gemma 4 E2B (Q4_0) — Portable",
        category="llm",
        tier="portable",
        url="https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/resolve/main/gemma-4-E2B-it-Q4_0.gguf",
        relative_path="models/gemma-4-E2B-it-Q4_0.gguf",
        size_mb=1850,
    ),
    # Tier 3: Balanced
    DownloadableArtifact(
        id="gemma4-e4b-q4_0",
        name="Gemma 4 E4B (Q4_0) — Balanced",
        category="llm",
        tier="balanced",
        url="https://huggingface.co/ggml-org/gemma-4-E4B-it-GGUF/resolve/main/gemma-4-E4B-it-Q4_0.gguf",
        relative_path="models/gemma-4-E4B-it-Q4_0.gguf",
        size_mb=2950,
    ),
    # Tier 4: Overdrive
    DownloadableArtifact(
        id="qwen3.5-9b-q4_k_m",
        name="Qwen 3.5 9B (Q4_K_M) — Overdrive",
        category="llm",
        tier="overdrive",
        url="https://huggingface.co/Qwen/Qwen3.5-9B-Instruct-GGUF/resolve/main/qwen3.5-9b-instruct-q4_k_m.gguf",
        relative_path="models/qwen3.5-9b-instruct-q4_k_m.gguf",
        size_mb=5600,
    ),
]

CATALOG_BY_ID: Dict[str, DownloadableArtifact] = {a.id: a for a in ARTIFACT_CATALOG}


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class SetupManager:
    """Manages local runtime directories, custom voice detection, and downloads."""

    def __init__(self, runtime_dir: str, audit_logger: AuditLogger) -> None:
        self._runtime_dir = runtime_dir
        self._audit = audit_logger
        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self.bin_dir = os.path.join(runtime_dir, "bin")
        self.models_dir = os.path.join(runtime_dir, "models")
        self.voices_dir = os.path.join(runtime_dir, "voices")
        self.gaben_voice_dir = os.path.join(self.voices_dir, "gaben")
        self.default_voice_dir = os.path.join(self.voices_dir, "default")
        self._manifest_path = os.path.join(runtime_dir, "checksums.json")

        for d in (self.bin_dir, self.models_dir, self.gaben_voice_dir, self.default_voice_dir):
            os.makedirs(d, exist_ok=True)

        self._progress: Dict[str, Any] = {
            "running": False,
            "current_item": "",
            "completed_items": [],
            "failed_item": "",
            "bytes_downloaded": 0,
            "total_bytes": 0,
            "percent": 0.0,
            "error": "",
        }

    def find_binary(self, name: str) -> Optional[str]:
        """Locate a binary inside runtime_dir/bin or system PATH."""
        candidates = [
            os.path.join(self.bin_dir, name),
            os.path.join(self.bin_dir, name, name),
            os.path.join(self.bin_dir, "piper", name),
        ]
        for path in candidates:
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        return shutil.which(name)

    def detect_custom_gaben_voice(self) -> Dict[str, Any]:
        """Check `runtime_dir/voices/gaben/` for a `.onnx` + `.onnx.json` pair."""
        onnx_path: Optional[str] = None
        config_path: Optional[str] = None
        if os.path.isdir(self.gaben_voice_dir):
            for fname in sorted(os.listdir(self.gaben_voice_dir)):
                if fname.endswith(".onnx"):
                    candidate_onnx = os.path.join(self.gaben_voice_dir, fname)
                    candidate_json = f"{candidate_onnx}.json"
                    if os.path.isfile(candidate_json):
                        onnx_path = candidate_onnx
                        config_path = candidate_json
                        break
        return {
            "detected": bool(onnx_path and config_path),
            "onnx_path": onnx_path,
            "config_path": config_path,
            "expected_dir": self.gaben_voice_dir,
        }

    def detect_fallback_voice(self) -> Dict[str, Any]:
        """Check `runtime_dir/voices/default/` for the fallback Piper voice."""
        onnx_path: Optional[str] = None
        config_path: Optional[str] = None
        if os.path.isdir(self.default_voice_dir):
            for fname in sorted(os.listdir(self.default_voice_dir)):
                if fname.endswith(".onnx"):
                    candidate_onnx = os.path.join(self.default_voice_dir, fname)
                    candidate_json = f"{candidate_onnx}.json"
                    if os.path.isfile(candidate_json):
                        onnx_path = candidate_onnx
                        config_path = candidate_json
                        break
        return {
            "detected": bool(onnx_path and config_path),
            "onnx_path": onnx_path,
            "config_path": config_path,
        }

    def list_installed_models(self) -> List[Dict[str, Any]]:
        """List all `.gguf` models in `runtime_dir/models/` (catalog + user-dropped)."""
        models: List[Dict[str, Any]] = []
        seen_paths = set()

        for item in ARTIFACT_CATALOG:
            if item.category != "llm":
                continue
            full_path = os.path.join(self._runtime_dir, item.relative_path)
            installed = os.path.isfile(full_path)
            seen_paths.add(os.path.abspath(full_path))
            models.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "tier": item.tier,
                    "path": full_path,
                    "size_mb": item.size_mb,
                    "installed": installed,
                }
            )

        # Include any user-supplied .gguf files dropped into models/
        if os.path.isdir(self.models_dir):
            for fname in sorted(os.listdir(self.models_dir)):
                if not fname.lower().endswith(".gguf"):
                    continue
                full_path = os.path.abspath(os.path.join(self.models_dir, fname))
                if full_path in seen_paths:
                    continue
                size_mb = round(os.path.getsize(full_path) / (1024 * 1024))
                models.append(
                    {
                        "id": f"custom:{fname}",
                        "name": f"Custom GGUF: {fname}",
                        "tier": "custom",
                        "path": full_path,
                        "size_mb": size_mb,
                        "installed": True,
                    }
                )
        return models

    def resolve_model_path(self, model_id: str) -> Optional[str]:
        """Resolve a catalog or custom model ID to its local file path if installed."""
        for m in self.list_installed_models():
            if m["id"] == model_id and m["installed"]:
                return str(m["path"])
        # Fallback: first installed GGUF model
        for m in self.list_installed_models():
            if m["installed"]:
                return str(m["path"])
        return None

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            progress_copy = dict(self._progress)
            progress_copy["completed_items"] = list(self._progress["completed_items"])

        binaries = {
            "llama_server": self.find_binary("llama-server"),
            "whisper_cli": self.find_binary("whisper-cli"),
            "piper": self.find_binary("piper"),
        }
        stt_path = os.path.join(self._runtime_dir, "models/ggml-tiny.en-q5_1.bin")
        return {
            "runtime_dir": self._runtime_dir,
            "binaries": {k: bool(v) for k, v in binaries.items()},
            "binary_paths": binaries,
            "stt_model_installed": os.path.isfile(stt_path),
            "stt_model_path": stt_path if os.path.isfile(stt_path) else None,
            "gaben_voice": self.detect_custom_gaben_voice(),
            "fallback_voice": self.detect_fallback_voice(),
            "models": self.list_installed_models(),
            "catalog": [asdict(a) for a in ARTIFACT_CATALOG],
            "download_progress": progress_copy,
        }

    def start_download(self, item_ids: List[str]) -> Dict[str, Any]:
        """Start an explicit user-triggered background download of catalog items."""
        valid_items = [CATALOG_BY_ID[i] for i in item_ids if i in CATALOG_BY_ID]
        if not valid_items:
            return {"ok": False, "error": "No valid catalog item IDs requested."}

        with self._lock:
            if self._progress["running"]:
                return {"ok": False, "error": "A download is already in progress."}
            self._cancel_event.clear()
            self._progress = {
                "running": True,
                "current_item": valid_items[0].name,
                "completed_items": [],
                "failed_item": "",
                "bytes_downloaded": 0,
                "total_bytes": 0,
                "percent": 0.0,
                "error": "",
            }

        self._audit.log_event(
            category="system",
            action="manual_download_started",
            status="ok",
            details={"items": [i.id for i in valid_items]},
        )

        self._worker = threading.Thread(
            target=self._download_worker,
            args=(valid_items,),
            daemon=True,
            name="gaiben-setup-downloader",
        )
        self._worker.start()
        return {"ok": True, "queued": [i.id for i in valid_items]}

    def cancel_download(self) -> Dict[str, Any]:
        self._cancel_event.set()
        self._audit.log_event(category="system", action="manual_download_cancelled", status="ok")
        return {"ok": True}

    def _record_checksum(self, item_id: str, sha256_hex: str) -> None:
        data: Dict[str, Any] = {}
        if os.path.isfile(self._manifest_path):
            try:
                with open(self._manifest_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data = raw
            except (OSError, json.JSONDecodeError):
                pass
        data[item_id] = {"sha256": sha256_hex, "verified_at": time.time()}
        try:
            with open(self._manifest_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError:
            pass

    def _download_worker(self, items: List[DownloadableArtifact]) -> None:
        try:
            for item in items:
                if self._cancel_event.is_set():
                    with self._lock:
                        self._progress["error"] = "Cancelled by user."
                    break
                self._download_single(item)
                with self._lock:
                    self._progress["completed_items"].append(item.id)
        except Exception as exc:
            with self._lock:
                self._progress["error"] = str(exc)
            self._audit.log_event(
                category="system",
                action="manual_download_failed",
                status="error",
                details={"error": str(exc)},
            )
        finally:
            with self._lock:
                self._progress["running"] = False

    def _download_single(self, item: DownloadableArtifact) -> None:
        dest_path = os.path.join(self._runtime_dir, item.relative_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        tmp_path = f"{dest_path}.part"

        with self._lock:
            self._progress["current_item"] = item.name
            self._progress["bytes_downloaded"] = 0
            self._progress["total_bytes"] = 0
            self._progress["percent"] = 0.0

        req = urllib.request.Request(
            item.url,
            headers={"User-Agent": "gAIben-Decky-Plugin/0.1.0"},
        )
        hasher = hashlib.sha256()
        ssl_ctx = build_ssl_context()
        try:
            try:
                with urllib.request.urlopen(req, timeout=30, context=ssl_ctx) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    with self._lock:
                        self._progress["total_bytes"] = total

                    downloaded = 0
                    with open(tmp_path, "wb") as out:
                        while True:
                            if self._cancel_event.is_set():
                                raise RuntimeError("Download cancelled by user.")
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            hasher.update(chunk)
                            downloaded += len(chunk)
                            with self._lock:
                                self._progress["bytes_downloaded"] = downloaded
                                if total > 0:
                                    self._progress["percent"] = round((downloaded / total) * 100.0, 1)
                digest = hasher.hexdigest()
            except (urllib.error.URLError, ssl.SSLError) as ssl_exc:
                err_str = str(ssl_exc)
                curl_bin = shutil.which("curl")
                if "CERTIFICATE_VERIFY_FAILED" not in err_str or not curl_bin:
                    raise
                # Fallback to host curl with sanitized environment if PyInstaller's OpenSSL lacks CA store
                res = subprocess.run(
                    [curl_bin, "-fsSL", "-o", tmp_path, item.url],
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                    shell=False,
                    env=clean_subprocess_env(),
                )
                if res.returncode != 0 or not os.path.isfile(tmp_path):
                    raise RuntimeError(f"curl download failed: {res.stderr.strip() or err_str}")
                size_now = os.path.getsize(tmp_path)
                with self._lock:
                    self._progress["bytes_downloaded"] = size_now
                    self._progress["total_bytes"] = size_now
                    self._progress["percent"] = 100.0
                digest = compute_sha256(tmp_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            with self._lock:
                self._progress["failed_item"] = item.id
            raise

        if item.sha256 and digest.lower() != item.sha256.lower():
            os.remove(tmp_path)
            with self._lock:
                self._progress["failed_item"] = item.id
            raise RuntimeError(
                f"SHA256 mismatch for {item.id}: expected {item.sha256}, got {digest}"
            )

        # Extract archive if needed, otherwise move directly
        if item.url.endswith(".tar.gz"):
            extract_dir = os.path.dirname(os.path.dirname(dest_path))
            with tarfile.open(tmp_path, "r:gz") as tf:
                # Guard against path traversal
                for member in tf.getmembers():
                    target = os.path.abspath(os.path.join(extract_dir, member.name))
                    if not target.startswith(os.path.abspath(extract_dir)):
                        raise RuntimeError(f"Unsafe tar member path: {member.name}")
                tf.extractall(extract_dir)
            os.remove(tmp_path)
        elif item.url.endswith(".zip") and item.archive_member:
            with zipfile.ZipFile(tmp_path, "r") as zf:
                matched = None
                for name in zf.namelist():
                    if os.path.basename(name) == item.archive_member:
                        matched = name
                        break
                if not matched:
                    raise RuntimeError(f"Binary '{item.archive_member}' not found in archive.")
                with zf.open(matched) as src, open(dest_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            os.remove(tmp_path)
        else:
            os.replace(tmp_path, dest_path)

        if item.category == "binary" and os.path.isfile(dest_path):
            os.chmod(dest_path, 0o755)

        self._record_checksum(item.id, digest)
        self._audit.log_event(
            category="system",
            action=f"downloaded:{item.id}",
            status="ok",
            details={"sha256": digest, "path": dest_path},
        )
