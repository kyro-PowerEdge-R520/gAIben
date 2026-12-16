"""Host hardware auto-detection and performance mode mapping for gAIben.

Inspects DMI product/vendor info, system RAM, dedicated VRAM vs unified APU
memory, and logical CPU threads without elevated privileges. Maps detected
hardware to one of four performance tiers: feather, portable, balanced, or
overdrive (with manual user override support).
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

from py_modules.env_utils import clean_subprocess_env


VALID_MODES = ("auto", "feather", "portable", "balanced", "overdrive")


@dataclass(frozen=True)
class ModeProfile:
    id: str
    label: str
    subtitle: str
    target_hardware: str
    recommended_model_id: str
    recommended_model_label: str
    ollama_keep_alive: str  # e.g. "60s", "120s", "-1" (resident)
    num_ctx: int
    num_threads: int
    idle_unload_seconds: int  # 0 = disabled (resident)
    gpu_offload: bool
    supports_vision: bool


MODE_PROFILES: Dict[str, ModeProfile] = {
    "feather": ModeProfile(
        id="feather",
        label="Feather",
        subtitle="Ultra Lightweight",
        target_hardware="16 GB handhelds (Steam Deck, base ROG Ally, 16 GB Legion Go)",
        recommended_model_id="qwen3.5:0.8b",
        recommended_model_label="Qwen 3.5 0.8B (or Qwen 3.5 2B)",
        ollama_keep_alive="60s",
        num_ctx=1024,
        num_threads=2,
        idle_unload_seconds=60,
        gpu_offload=False,
        supports_vision=True,
    ),
    "portable": ModeProfile(
        id="portable",
        label="Portable",
        subtitle="Lightweight",
        target_hardware="24–32 GB handhelds (ROG Ally X, 32 GB Legion Go S / Go 2)",
        recommended_model_id="qwen3.5:2b",
        recommended_model_label="Qwen 3.5 2B (or Gemma 4 E2B)",
        ollama_keep_alive="120s",
        num_ctx=2048,
        num_threads=4,
        idle_unload_seconds=120,
        gpu_offload=False,
        supports_vision=True,
    ),
    "balanced": ModeProfile(
        id="balanced",
        label="Balanced",
        subtitle="Medium",
        target_hardware="Desktop/laptop with 8–12 GB dedicated VRAM",
        recommended_model_id="qwen3.5:4b",
        recommended_model_label="Qwen 3.5 4B (or Gemma 4 E4B / Qwen 3.5 2B)",
        ollama_keep_alive="-1",
        num_ctx=4096,
        num_threads=0,
        idle_unload_seconds=0,
        gpu_offload=True,
        supports_vision=True,
    ),
    "overdrive": ModeProfile(
        id="overdrive",
        label="Overdrive",
        subtitle="Advanced",
        target_hardware="High-end desktop with 16 GB+ dedicated VRAM",
        recommended_model_id="gemma4:e4b",
        recommended_model_label="Gemma 4 E4B (or Qwen 3.5 4B / Qwen 3.5 9B)",
        ollama_keep_alive="-1",
        num_ctx=8192,
        num_threads=0,
        idle_unload_seconds=0,
        gpu_offload=True,
        supports_vision=True,
    ),
}


@dataclass
class HardwareInfo:
    device_name: str
    device_family: str
    is_handheld: bool
    sys_vendor: str
    product_name: str
    ram_gb: float
    vram_gb: float
    is_dedicated_vram: bool
    cpu_threads: int
    recommended_mode: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _read_text_file(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return ""


def identify_device(product_name: str, sys_vendor: str) -> Tuple[str, str, bool]:
    """Identify handheld device or generic desktop/laptop from DMI strings.

    Returns (device_name, device_family, is_handheld).
    """
    prod = (product_name or "").strip()
    vendor = (sys_vendor or "").strip()
    prod_upper = prod.upper()
    vendor_upper = vendor.upper()

    # Steam Deck
    if "JUPITER" in prod_upper:
        return ("Steam Deck (LCD)", "steam_deck", True)
    if "GALILEO" in prod_upper:
        return ("Steam Deck (OLED)", "steam_deck", True)

    # Lenovo Legion Go family
    if "83E1" in prod_upper:
        return ("Lenovo Legion Go", "legion_go", True)
    if any(code in prod_upper for code in ("83L3", "83N6", "83Q2", "83Q3")):
        return ("Lenovo Legion Go S", "legion_go", True)
    if any(code in prod_upper for code in ("83N0", "83N1")):
        return ("Lenovo Legion Go 2", "legion_go", True)
    if "LEGION GO" in prod_upper:
        return (prod, "legion_go", True)

    # ASUS ROG Ally family
    if "ROG XBOX ALLY" in prod_upper:
        return ("ASUS ROG Xbox Ally", "rog_ally", True)
    if "RC72LA" in prod_upper or "ROG ALLY X" in prod_upper:
        return ("ASUS ROG Ally X", "rog_ally", True)
    if "RC71L" in prod_upper or "ROG ALLY" in prod_upper:
        return ("ASUS ROG Ally", "rog_ally", True)

    # Generic Desktop / Laptop
    if vendor and prod and vendor_upper not in prod_upper:
        label = f"{vendor} {prod}"
    elif prod:
        label = prod
    elif vendor:
        label = f"{vendor} Linux PC"
    else:
        label = "Generic Linux Desktop / Laptop"
    return (label, "desktop", False)


def detect_ram_gb(meminfo_path: str = "/proc/meminfo") -> float:
    """Parse /proc/meminfo MemTotal into gigabytes."""
    raw = _read_text_file(meminfo_path)
    for line in raw.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2:
                try:
                    kb = int(parts[1])
                    return round(kb / (1024.0 * 1024.0), 1)
                except ValueError:
                    pass
    return 0.0


def _detect_drm_vram_gb(drm_glob: str = "/sys/class/drm/card*/device/mem_info_vram_total") -> float:
    max_bytes = 0
    for path in glob.glob(drm_glob):
        val = _read_text_file(path)
        if val.isdigit():
            max_bytes = max(max_bytes, int(val))
    if max_bytes > 0:
        return round(max_bytes / (1024.0 ** 3), 1)
    return 0.0


def _detect_nvidia_vram_gb() -> float:
    if not shutil.which("nvidia-smi"):
        return 0.0
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
            shell=False,
            env=clean_subprocess_env(),
        )
        if res.returncode != 0:
            return 0.0
        max_mib = 0.0
        for line in res.stdout.splitlines():
            line = line.strip()
            if line:
                try:
                    max_mib = max(max_mib, float(line))
                except ValueError:
                    continue
        if max_mib > 0:
            return round(max_mib / 1024.0, 1)
    except (OSError, subprocess.SubprocessError):
        return 0.0
    return 0.0


def detect_vram(
    is_handheld: bool,
    drm_glob: str = "/sys/class/drm/card*/device/mem_info_vram_total",
    allow_nvidia_smi: bool = True,
) -> Tuple[float, bool]:
    """Detect GPU VRAM in GB and whether it is dedicated (vs unified APU memory)."""
    nvidia_gb = _detect_nvidia_vram_gb() if allow_nvidia_smi else 0.0
    if nvidia_gb > 0:
        return (nvidia_gb, True)

    drm_gb = _detect_drm_vram_gb(drm_glob=drm_glob)
    if drm_gb > 0:
        # Known handhelds (Steam Deck, Legion Go, ROG Ally) use unified APU memory
        if is_handheld:
            return (drm_gb, False)
        # On desktops/laptops, >= 6 GB reported in mem_info_vram_total is typically dedicated VRAM
        # (integrated APUs usually report 512 MB - 4 GB carveout)
        is_dedicated = drm_gb >= 6.0
        return (drm_gb, is_dedicated)

    return (0.0, False)


def recommend_mode(
    is_handheld: bool,
    ram_gb: float,
    vram_gb: float,
    is_dedicated_vram: bool,
) -> str:
    """Select the recommended performance mode from hardware specs."""
    if is_dedicated_vram:
        if vram_gb >= 15.0:
            return "overdrive"
        if vram_gb >= 7.5:
            return "balanced"

    if is_handheld:
        if ram_gb >= 22.0:
            return "portable"
        return "feather"

    # Generic desktop/laptop without large dedicated VRAM (e.g. APU / iGPU)
    if ram_gb >= 22.0:
        return "portable"
    return "feather"


def detect_hardware(
    dmi_product_path: str = "/sys/class/dmi/id/product_name",
    dmi_vendor_path: str = "/sys/class/dmi/id/sys_vendor",
    meminfo_path: str = "/proc/meminfo",
    drm_glob: str = "/sys/class/drm/card*/device/mem_info_vram_total",
    allow_nvidia_smi: bool = True,
) -> HardwareInfo:
    """Run full non-privileged hardware detection and return HardwareInfo."""
    product_name = _read_text_file(dmi_product_path)
    sys_vendor = _read_text_file(dmi_vendor_path)
    device_name, device_family, is_handheld = identify_device(product_name, sys_vendor)
    ram_gb = detect_ram_gb(meminfo_path=meminfo_path)
    vram_gb, is_dedicated_vram = detect_vram(
        is_handheld=is_handheld,
        drm_glob=drm_glob,
        allow_nvidia_smi=allow_nvidia_smi,
    )
    cpu_threads = os.cpu_count() or 4
    rec = recommend_mode(
        is_handheld=is_handheld,
        ram_gb=ram_gb,
        vram_gb=vram_gb,
        is_dedicated_vram=is_dedicated_vram,
    )
    return HardwareInfo(
        device_name=device_name,
        device_family=device_family,
        is_handheld=is_handheld,
        sys_vendor=sys_vendor,
        product_name=product_name,
        ram_gb=ram_gb,
        vram_gb=vram_gb,
        is_dedicated_vram=is_dedicated_vram,
        cpu_threads=cpu_threads,
        recommended_mode=rec,
    )


def resolve_mode_profile(mode_override: str, hw: HardwareInfo) -> ModeProfile:
    """Resolve 'auto' or an explicit mode name to its ModeProfile."""
    normalized = (mode_override or "auto").strip().lower()
    if normalized == "auto" or normalized not in MODE_PROFILES:
        return MODE_PROFILES[hw.recommended_mode]
    return MODE_PROFILES[normalized]


def get_all_mode_profiles() -> List[Dict[str, Any]]:
    """Return serialized list of all 4 performance mode profiles in order."""
    return [asdict(MODE_PROFILES[k]) for k in ("feather", "portable", "balanced", "overdrive")]
