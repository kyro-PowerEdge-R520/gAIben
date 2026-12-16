"""Transparent first-run setup & Ollama/model manager for gAIben.

- Detects system `ollama` (`PATH`) first, then plugin-local `runtime_dir/bin/ollama`.
- If `ollama` is missing, installs the official user-space Linux bundle
  (`https://ollama.com/download/ollama-linux-amd64.tgz`, no `sudo` required)
  into `DECKY_PLUGIN_RUNTIME_DIR`.
- Pulls local LLM models via `ollama pull <model>` with live progress parsing.
- Resolves Piper and Whisper binary URLs dynamically via GitHub Releases API
  instead of hardcoded version tags so downloads never 404.
- Never performs outbound network requests automatically on startup — downloads
  only run when explicitly triggered by the user from the QAM.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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
from typing import Any, Callable, Dict, List, Optional

from py_modules.audit import AuditLogger
from py_modules.env_utils import build_ssl_context, clean_subprocess_env
from py_modules.llm_manager import (
    OLLAMA_BASE_URL,
    OLLAMA_HOST_PORT,
    detect_ollama_binary,
)
from py_modules.logger import get_logger, log_subprocess


OLLAMA_LINUX_BUNDLE_URL = "https://ollama.com/download/ollama-linux-amd64.tgz"


@dataclass(frozen=True)
class DownloadableArtifact:
    id: str
    name: str
    category: str  # "ollama_runtime" | "ollama_model" | "github_binary" | "stt_model" | "voice"
    tier: str      # "all" | "feather" | "portable" | "balanced" | "overdrive"
    url: str = ""
    relative_path: str = ""
    size_mb: int = 0
    sha256: str = ""
    github_repo: str = ""
    asset_pattern: str = ""
    archive_member: str = ""
    ollama_tag: str = ""
    optional_binary: bool = False


ARTIFACT_CATALOG: List[DownloadableArtifact] = [
    # Ollama user-space Linux runtime (resolved dynamically via GitHub Releases API;
    # skipped automatically if system ollama is already in PATH)
    DownloadableArtifact(
        id="ollama-runtime",
        name="Ollama Linux Runtime (user-space)",
        category="ollama_runtime",
        tier="all",
        github_repo="ollama/ollama",
        asset_pattern=r"^ollama-linux-amd64\.(tar\.zst|tgz|tar\.gz)$",
        relative_path="bin/ollama",
        size_mb=170,
    ),
    # Piper TTS (resolved dynamically via GitHub Releases API; extracts intact to runtime_dir/piper/)
    DownloadableArtifact(
        id="bin-piper",
        name="Piper TTS (linux x86_64)",
        category="github_binary",
        tier="all",
        github_repo="rhasspy/piper",
        asset_pattern=r"^piper_linux_x86_64\.tar\.gz$",
        relative_path="piper/piper",
        size_mb=24,
    ),
    # Whisper.cpp CLI (resolved dynamically via GitHub Releases API; optional if upstream has no linux x64 zip)
    DownloadableArtifact(
        id="bin-whisper-cli",
        name="whisper.cpp (whisper-cli linux x64)",
        category="github_binary",
        tier="all",
        github_repo="ggml-org/whisper.cpp",
        asset_pattern=r"linux.*(x64|x86_64).*\.(zip|tar\.gz)$",
        relative_path="bin/whisper-cli",
        archive_member="whisper-cli",
        size_mb=12,
        optional_binary=True,
    ),
    # Local Whisper STT model (tiny.en)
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
    # Ollama Model Tiers (Qwen 3.5 & Gemma 4 — natively multimodal + tool-calling)
    # Feather
    DownloadableArtifact(
        id="qwen3.5:2b",
        name="Qwen 3.5 2B — Feather (Default)",
        category="ollama_model",
        tier="feather",
        ollama_tag="qwen3.5:2b",
        size_mb=1500,
    ),
    DownloadableArtifact(
        id="qwen3.5:0.8b",
        name="Qwen 3.5 0.8B — Feather (Ultra-Light)",
        category="ollama_model",
        tier="feather",
        ollama_tag="qwen3.5:0.8b",
        size_mb=600,
    ),
    # Portable
    DownloadableArtifact(
        id="qwen3.5:4b",
        name="Qwen 3.5 4B — Portable (Default)",
        category="ollama_model",
        tier="portable",
        ollama_tag="qwen3.5:4b",
        size_mb=2700,
    ),
    DownloadableArtifact(
        id="gemma4:e2b",
        name="Gemma 4 E2B — Portable",
        category="ollama_model",
        tier="portable",
        ollama_tag="gemma4:e2b",
        size_mb=2200,
    ),
    # Balanced
    DownloadableArtifact(
        id="qwen3.5:9b",
        name="Qwen 3.5 9B — Balanced (Default)",
        category="ollama_model",
        tier="balanced",
        ollama_tag="qwen3.5:9b",
        size_mb=5800,
    ),
    DownloadableArtifact(
        id="gemma4:12b",
        name="Gemma 4 12B — Balanced",
        category="ollama_model",
        tier="balanced",
        ollama_tag="gemma4:12b",
        size_mb=7500,
    ),
    DownloadableArtifact(
        id="gemma4:e4b",
        name="Gemma 4 E4B — Balanced (Light)",
        category="ollama_model",
        tier="balanced",
        ollama_tag="gemma4:e4b",
        size_mb=3600,
    ),
    # Overdrive
    DownloadableArtifact(
        id="gemma4:26b",
        name="Gemma 4 26B — Overdrive (Default)",
        category="ollama_model",
        tier="overdrive",
        ollama_tag="gemma4:26b",
        size_mb=16500,
    ),
    DownloadableArtifact(
        id="qwen3.5:27b",
        name="Qwen 3.5 27B — Overdrive",
        category="ollama_model",
        tier="overdrive",
        ollama_tag="qwen3.5:27b",
        size_mb=17000,
    ),
]

CATALOG_BY_ID: Dict[str, DownloadableArtifact] = {a.id: a for a in ARTIFACT_CATALOG}


def select_release_asset_url(assets: List[Dict[str, Any]], pattern: str) -> Optional[str]:
    """Match a GitHub release asset's `browser_download_url` by filename regex."""
    rx = re.compile(pattern, re.IGNORECASE)
    for asset in assets or []:
        name = str(asset.get("name") or "")
        dl_url = str(asset.get("browser_download_url") or "")
        if dl_url and rx.search(name):
            return dl_url
    return None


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
    """Manages local runtime directories, Ollama installation/pulls, and voice detection."""

    def __init__(
        self,
        runtime_dir: str,
        audit_logger: AuditLogger,
        ensure_ollama_running: Optional[Callable[[], bool]] = None,
    ) -> None:
        self._runtime_dir = runtime_dir
        self._audit = audit_logger
        self._ensure_ollama_running = ensure_ollama_running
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
            "skipped_items": [],
            "failed_item": "",
            "bytes_downloaded": 0,
            "total_bytes": 0,
            "percent": 0.0,
            "status_message": "",
            "error": "",
        }

    def set_ensure_ollama_callback(self, cb: Callable[[], bool]) -> None:
        self._ensure_ollama_running = cb

    def find_binary(self, name: str) -> Optional[str]:
        """Locate a binary inside system PATH or plugin runtime directories."""
        if name == "ollama":
            path, _ = detect_ollama_binary(self._runtime_dir)
            return path

        if name == "whisper-cli":
            # Check system PATH first (whisper-cli, whisper-cpp), then plugin-local bin/
            checked: List[str] = []
            for sys_name in ("whisper-cli", "whisper-cpp"):
                found = shutil.which(sys_name)
                checked.append(f"PATH:{sys_name}={found}")
                if found:
                    get_logger().debug("find_binary(whisper-cli) matched %s | checked=%r", found, checked)
                    return found
            for local_name in ("whisper-cli", "whisper-cpp", "main"):
                cand = os.path.join(self.bin_dir, local_name)
                ok = os.path.isfile(cand) and os.access(cand, os.X_OK)
                checked.append(f"{cand}={ok}")
                if ok:
                    get_logger().debug("find_binary(whisper-cli) matched %s | checked=%r", cand, checked)
                    return cand
            get_logger().info("find_binary(whisper-cli) not found | checked=%r", checked)
            return None

        if name == "piper":
            # Prefer plugin-local intact piper/ bundle (with shared libs + espeak-ng-data), then system PATH
            candidates = [
                os.path.join(self._runtime_dir, "piper", "piper"),
                os.path.join(self.bin_dir, "piper", "piper"),
                os.path.join(self.bin_dir, "piper"),
            ]
            for path in candidates:
                if os.path.isfile(path) and os.access(path, os.X_OK):
                    return path
            return shutil.which("piper")

        candidates = [
            os.path.join(self.bin_dir, name),
            os.path.join(self.bin_dir, name, name),
        ]
        for path in candidates:
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        return shutil.which(name)

    def detect_custom_gaben_voice(self) -> Dict[str, Any]:
        onnx_path: Optional[str] = None
        config_path: Optional[str] = None
        if os.path.isdir(self.gaben_voice_dir):
            for fname in sorted(os.listdir(self.gaben_voice_dir)):
                if fname.endswith(".onnx"):
                    candidate_onnx = os.path.join(self.gaben_voice_dir, fname)
                    candidate_json = f"{candidate_onnx}.json"
                    if (
                        os.path.isfile(candidate_onnx)
                        and os.path.getsize(candidate_onnx) > 0
                        and os.path.isfile(candidate_json)
                        and os.path.getsize(candidate_json) > 0
                    ):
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
        onnx_path: Optional[str] = None
        config_path: Optional[str] = None
        if os.path.isdir(self.default_voice_dir):
            for fname in sorted(os.listdir(self.default_voice_dir)):
                if fname.endswith(".onnx"):
                    candidate_onnx = os.path.join(self.default_voice_dir, fname)
                    candidate_json = f"{candidate_onnx}.json"
                    if (
                        os.path.isfile(candidate_onnx)
                        and os.path.getsize(candidate_onnx) > 0
                        and os.path.isfile(candidate_json)
                        and os.path.getsize(candidate_json) > 0
                    ):
                        onnx_path = candidate_onnx
                        config_path = candidate_json
                        break
        return {
            "detected": bool(onnx_path and config_path),
            "onnx_path": onnx_path,
            "config_path": config_path,
            "expected_dir": self.default_voice_dir,
        }

    def _query_ollama_installed_tags(self) -> List[str]:
        try:
            req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [str(m.get("name", "")) for m in (data.get("models") or []) if m.get("name")]
        except (urllib.error.URLError, OSError, json.JSONDecodeError, TimeoutError):
            return []

    def list_installed_models(self) -> List[Dict[str, Any]]:
        """List curated tier Ollama models + any other models pulled in local Ollama."""
        installed_tags = self._query_ollama_installed_tags()
        installed_set = set(installed_tags)
        models: List[Dict[str, Any]] = []
        seen_ids = set()

        for item in ARTIFACT_CATALOG:
            if item.category != "ollama_model":
                continue
            tag = item.ollama_tag
            is_installed = (
                tag in installed_set
                or f"{tag}:latest" in installed_set
                or any(t.startswith(f"{tag}-") for t in installed_set)
            )
            seen_ids.add(tag)
            models.append(
                {
                    "id": tag,
                    "name": item.name,
                    "tier": item.tier,
                    "path": tag,
                    "size_mb": item.size_mb,
                    "installed": is_installed,
                }
            )

        for tag in sorted(installed_tags):
            base_tag = tag[:-7] if tag.endswith(":latest") else tag
            if tag in seen_ids or base_tag in seen_ids:
                continue
            models.append(
                {
                    "id": tag,
                    "name": f"Ollama Local: {tag}",
                    "tier": "custom",
                    "path": tag,
                    "size_mb": 0,
                    "installed": True,
                }
            )
        return models

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            progress_copy = dict(self._progress)
            progress_copy["completed_items"] = list(self._progress["completed_items"])
            progress_copy["skipped_items"] = list(self._progress["skipped_items"])

        ollama_path, ollama_source = detect_ollama_binary(self._runtime_dir)
        binaries = {
            "ollama": ollama_path,
            "whisper_cli": self.find_binary("whisper-cli"),
            "piper": self.find_binary("piper"),
        }
        stt_path = os.path.join(self._runtime_dir, "models/ggml-tiny.en-q5_1.bin")
        return {
            "runtime_dir": self._runtime_dir,
            "ollama_source": ollama_source,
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
        """Start an explicit user-triggered background download/pull of catalog items."""
        valid_items: List[DownloadableArtifact] = []
        skipped: List[str] = []
        existing_ollama, ollama_source = detect_ollama_binary(self._runtime_dir)

        for item_id in item_ids:
            item = CATALOG_BY_ID.get(item_id)
            if item is None:
                continue
            # Skip Ollama user-space download cleanly when system or local ollama is already installed
            if item.category == "ollama_runtime" and existing_ollama:
                skipped.append(f"ollama ({ollama_source})")
                continue
            valid_items.append(item)

        if not valid_items:
            return {
                "ok": False,
                "error": "Nothing new to download — requested items are already installed.",
            }

        with self._lock:
            if self._progress["running"]:
                return {"ok": False, "error": "A download is already in progress."}
            self._cancel_event.clear()
            self._progress = {
                "running": True,
                "current_item": valid_items[0].name,
                "completed_items": [],
                "skipped_items": skipped,
                "failed_item": "",
                "bytes_downloaded": 0,
                "total_bytes": 0,
                "percent": 0.0,
                "status_message": "",
                "error": "",
            }

        self._audit.log_event(
            category="system",
            action="manual_download_started",
            status="ok",
            details={"items": [i.id for i in valid_items], "skipped": skipped},
        )

        self._worker = threading.Thread(
            target=self._download_worker,
            args=(valid_items,),
            daemon=True,
            name="gaiben-setup-downloader",
        )
        self._worker.start()
        return {"ok": True, "queued": [i.id for i in valid_items], "skipped": skipped}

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

    def _fetch_json(self, url: str, component_id: str = "github_api") -> Dict[str, Any]:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "gAIben",
                "Accept": "application/vnd.github+json",
            },
        )
        ssl_ctx = build_ssl_context()
        try:
            with urllib.request.urlopen(req, timeout=20, context=ssl_ctx) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Download error ({component_id}): HTTP {exc.code} for {url}") from exc
        except (urllib.error.URLError, ssl.SSLError) as exc:
            curl_bin = shutil.which("curl")
            if "CERTIFICATE_VERIFY_FAILED" not in str(exc) or not curl_bin:
                raise RuntimeError(f"Download error ({component_id}): {exc} for {url}") from exc
            res = subprocess.run(
                [curl_bin, "-fsSL", "-H", "User-Agent: gAIben", "-H", "Accept: application/vnd.github+json", url],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
                shell=False,
                env=clean_subprocess_env(),
            )
            if res.returncode != 0:
                raise RuntimeError(
                    f"Download error ({component_id}): curl failed for {url}: {res.stderr.strip()}"
                )
            return json.loads(res.stdout)

    def _resolve_github_asset_url(self, repo: str, pattern: str, component_id: str) -> Optional[str]:
        """Resolve latest release asset URL dynamically via GitHub Releases API."""
        api_url = f"https://api.github.com/repos/{repo}/releases/latest"
        release = self._fetch_json(api_url, component_id=component_id)
        return select_release_asset_url(release.get("assets") or [], pattern)

    def _download_worker(self, items: List[DownloadableArtifact]) -> None:
        installed_labels: List[str] = []
        try:
            for item in items:
                if self._cancel_event.is_set():
                    with self._lock:
                        self._progress["error"] = "Cancelled by user."
                        self._progress["status_message"] = "Download cancelled by user."
                    break

                installed = True
                if item.category == "ollama_runtime":
                    self._install_ollama_if_needed(item)
                elif item.category == "ollama_model":
                    self._pull_ollama_model(item)
                elif item.category == "github_binary":
                    installed = self._download_github_binary(item)
                else:
                    dest_path = os.path.join(self._runtime_dir, item.relative_path)
                    if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
                        with self._lock:
                            self._progress["skipped_items"].append(item.id)
                        installed = False
                    else:
                        self._download_url_to_path(item, item.url)

                if installed:
                    installed_labels.append(item.id)
                    with self._lock:
                        self._progress["completed_items"].append(item.id)

            if not self._cancel_event.is_set():
                summary = ", ".join(installed_labels) if installed_labels else "all components already installed"
                with self._lock:
                    self._progress["percent"] = 100.0
                    self._progress["status_message"] = f"Setup complete: {summary}"
        except Exception as exc:
            with self._lock:
                self._progress["error"] = str(exc)
                self._progress["status_message"] = f"Download failed: {exc}"
            self._audit.log_event(
                category="system",
                action="manual_download_failed",
                status="error",
                details={"error": str(exc)},
            )
        finally:
            with self._lock:
                self._progress["running"] = False

    def _install_ollama_if_needed(self, item: DownloadableArtifact) -> None:
        existing, source = detect_ollama_binary(self._runtime_dir)
        if existing:
            self._audit.log_event(
                category="system",
                action="ollama_detected",
                status="ok",
                details={"source": source, "path": existing},
            )
            return
        url = self._resolve_github_asset_url(item.github_repo, item.asset_pattern, component_id=item.id)
        if not url:
            raise RuntimeError(
                f"Download error ({item.id}): No Linux amd64 archive found in {item.github_repo} releases."
            )
        self._download_url_to_path(item, url, extract_root=self._runtime_dir)

    def _pull_ollama_model(self, item: DownloadableArtifact) -> None:
        ollama_bin, _ = detect_ollama_binary(self._runtime_dir)
        if not ollama_bin:
            raise RuntimeError("Ollama binary not found. Install Ollama first.")

        if self._ensure_ollama_running:
            self._ensure_ollama_running()
            # Give freshly spawned ollama serve a moment to bind 127.0.0.1:11434
            for _ in range(10):
                if self._query_ollama_installed_tags() is not None:
                    try:
                        req = urllib.request.Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
                        with urllib.request.urlopen(req, timeout=1.0):
                            break
                    except (urllib.error.URLError, OSError, TimeoutError):
                        time.sleep(0.5)

        with self._lock:
            self._progress["current_item"] = f"Pulling {item.ollama_tag} via Ollama"
            self._progress["bytes_downloaded"] = 0
            self._progress["total_bytes"] = item.size_mb * 1024 * 1024
            self._progress["percent"] = 0.0

        env = clean_subprocess_env()
        env["OLLAMA_HOST"] = OLLAMA_HOST_PORT
        cmd = [ollama_bin, "pull", item.ollama_tag]

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            shell=False,
            env=env,
        )
        pct_rx = re.compile(r"(\d{1,3})%")
        last_line = ""
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._cancel_event.is_set():
                    proc.terminate()
                    raise RuntimeError("Model pull cancelled by user.")
                line = raw_line.strip()
                if line:
                    last_line = line
                m = pct_rx.search(line)
                if m:
                    pct = min(100.0, float(m.group(1)))
                    with self._lock:
                        self._progress["percent"] = pct
                        self._progress["bytes_downloaded"] = int(
                            (pct / 100.0) * (item.size_mb * 1024 * 1024)
                        )
            rc = proc.wait(timeout=30)
            if rc != 0:
                raise RuntimeError(f"ollama pull {item.ollama_tag} failed: {last_line}")
        finally:
            if proc.poll() is None:
                proc.kill()

        with self._lock:
            self._progress["percent"] = 100.0

        self._audit.log_event(
            category="system",
            action=f"ollama_pulled:{item.ollama_tag}",
            status="ok",
            command=cmd,
        )

    def _download_github_binary(self, item: DownloadableArtifact) -> bool:
        bin_name = os.path.basename(item.relative_path)
        if item.id == "bin-piper":
            # Only treat piper as installed if intact bundle (with espeak-ng-data) or system piper exists
            existing = self.find_binary("piper")
            if existing:
                piper_dir = os.path.dirname(os.path.abspath(existing))
                if os.path.isdir(os.path.join(piper_dir, "espeak-ng-data")) or not existing.startswith(
                    self._runtime_dir
                ):
                    with self._lock:
                        self._progress["skipped_items"].append(item.id)
                    return False
        elif self.find_binary(bin_name):
            with self._lock:
                self._progress["skipped_items"].append(item.id)
            return False

        url = self._resolve_github_asset_url(item.github_repo, item.asset_pattern, component_id=item.id)
        if not url:
            if item.optional_binary:
                with self._lock:
                    self._progress["skipped_items"].append(f"{item.id} (install via yay -S whisper.cpp)")
                self._audit.log_event(
                    category="system",
                    action=f"skipped_optional:{item.id}",
                    status="ok",
                    details={"reason": f"No Linux x86_64 release asset found in {item.github_repo}"},
                )
                return False
            raise RuntimeError(
                f"Download error ({item.id}): No Linux x86_64 release asset found in {item.github_repo}."
            )
        extract_root = self._runtime_dir if item.id == "bin-piper" else None
        self._download_url_to_path(item, url, extract_root=extract_root)
        return True

    def _download_url_to_path(
        self,
        item: DownloadableArtifact,
        url: str,
        extract_root: Optional[str] = None,
    ) -> None:
        dest_path = os.path.join(self._runtime_dir, item.relative_path)
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        tmp_path = f"{dest_path}.part"

        with self._lock:
            self._progress["current_item"] = item.name
            self._progress["bytes_downloaded"] = 0
            self._progress["total_bytes"] = 0
            self._progress["percent"] = 0.0

        get_logger().info("Downloading %s from %s -> %s", item.id, url, dest_path)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "gAIben"},
        )
        hasher = hashlib.sha256()
        ssl_ctx = build_ssl_context()
        try:
            try:
                with urllib.request.urlopen(req, timeout=30, context=ssl_ctx) as resp:
                    get_logger().info("HTTP %s for %s (%s)", getattr(resp, "status", 200), item.id, url)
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
            except urllib.error.HTTPError as http_exc:
                raise RuntimeError(
                    f"Download error ({item.id}): HTTP {http_exc.code} for {url}"
                ) from http_exc
            except (urllib.error.URLError, ssl.SSLError) as ssl_exc:
                err_str = str(ssl_exc)
                curl_bin = shutil.which("curl")
                if "CERTIFICATE_VERIFY_FAILED" not in err_str or not curl_bin:
                    raise RuntimeError(
                        f"Download error ({item.id}): {err_str} for {url}"
                    ) from ssl_exc
                res = subprocess.run(
                    [curl_bin, "-fsSL", "-H", "User-Agent: gAIben", "-o", tmp_path, url],
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                    shell=False,
                    env=clean_subprocess_env(),
                )
                if res.returncode != 0 or not os.path.isfile(tmp_path):
                    raise RuntimeError(
                        f"Download error ({item.id}): curl failed for {url}: {res.stderr.strip() or err_str}"
                    )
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

        if url.endswith(".tar.zst"):
            extract_dir = extract_root or os.path.dirname(os.path.dirname(dest_path))
            os.makedirs(extract_dir, exist_ok=True)
            tar_bin = shutil.which("tar")
            if not tar_bin:
                raise RuntimeError(f"Download error ({item.id}): 'tar' binary not found to extract {url}")
            res = subprocess.run(
                [tar_bin, "--zstd", "-xf", tmp_path, "-C", extract_dir],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                shell=False,
                env=clean_subprocess_env(),
            )
            if res.returncode != 0:
                zstd_bin = shutil.which("zstd")
                if not zstd_bin:
                    raise RuntimeError(
                        f"Download error ({item.id}): Failed to extract .tar.zst ({res.stderr.strip()})"
                    )
                tar_tmp = f"{tmp_path}.tar"
                dres = subprocess.run(
                    [zstd_bin, "-d", "-f", tmp_path, "-o", tar_tmp],
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                    shell=False,
                    env=clean_subprocess_env(),
                )
                if dres.returncode != 0:
                    raise RuntimeError(
                        f"Download error ({item.id}): zstd decompress failed: {dres.stderr.strip()}"
                    )
                with tarfile.open(tar_tmp, "r:") as tf:
                    tf.extractall(extract_dir)
                os.remove(tar_tmp)
            os.remove(tmp_path)
        elif url.endswith(".tar.gz") or url.endswith(".tgz"):
            extract_dir = extract_root or os.path.dirname(os.path.dirname(dest_path))
            os.makedirs(extract_dir, exist_ok=True)
            with tarfile.open(tmp_path, "r:gz") as tf:
                abs_extract = os.path.abspath(extract_dir)
                for member in tf.getmembers():
                    target = os.path.abspath(os.path.join(abs_extract, member.name))
                    if not target.startswith(abs_extract):
                        raise RuntimeError(f"Unsafe tar member path: {member.name}")
                tf.extractall(extract_dir)
            os.remove(tmp_path)
        elif url.endswith(".zip") and item.archive_member:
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

        if item.category in ("ollama_runtime", "github_binary") and os.path.isfile(dest_path):
            os.chmod(dest_path, 0o755)

        if dest_path.endswith(".onnx.json") and os.path.isfile(dest_path):
            from py_modules.tts_pipeline import sanitize_piper_config

            sanitize_piper_config(dest_path)

        parent_dir = os.path.dirname(dest_path)
        top_entries = sorted(os.listdir(parent_dir))[:25] if os.path.isdir(parent_dir) else []
        get_logger().info(
            "Installed %s -> %s (exists=%s) | dir_contents(%s)=%r",
            item.id,
            dest_path,
            os.path.isfile(dest_path),
            parent_dir,
            top_entries,
        )

        self._record_checksum(item.id, digest)
        self._audit.log_event(
            category="system",
            action=f"downloaded:{item.id}",
            status="ok",
            details={"sha256": digest, "path": dest_path},
        )
