"""Subprocess environment sanitizer and SSL CA context helpers for Decky Loader.

Decky Loader ships inside a PyInstaller bundle whose `LD_LIBRARY_PATH` points
at `/tmp/_MEI...` containing bundled shared libraries (e.g. older `libffi.so.8`)
and whose bundled OpenSSL may not know the host distro's CA certificate bundle.
"""

from __future__ import annotations

import os
import ssl
import sys
from typing import Dict, Optional


SYSTEM_CA_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Arch / CachyOS / Debian / Ubuntu / SteamOS
    "/etc/pki/tls/certs/ca-bundle.crt",    # Fedora / RHEL / Bazzite
    "/etc/ssl/cert.pem",                   # Alpine / macOS / OpenBSD
)


def _is_meipass_segment(segment: str, meipass: str) -> bool:
    if not segment:
        return False
    norm = os.path.normpath(segment)
    if meipass and norm.startswith(os.path.normpath(meipass)):
        return True
    base = os.path.basename(norm)
    if base.startswith("_MEI") or "/_MEI" in norm:
        return True
    return False


def clean_subprocess_env(base_env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Return a copy of `os.environ` stripped of PyInstaller `_MEIPASS` pollution.

    - Restores `LD_LIBRARY_PATH_ORIG` if PyInstaller saved it; otherwise removes
      any `_MEI*` segments from `LD_LIBRARY_PATH` (and unsets it if empty).
    - Removes `_MEI*` entries from `PATH`, `PYTHONHOME`, and `PYTHONPATH`.
    """
    env = dict(os.environ if base_env is None else base_env)
    meipass = str(getattr(sys, "_MEIPASS", "") or "")

    # Restore or sanitize LD_LIBRARY_PATH
    if "LD_LIBRARY_PATH_ORIG" in env:
        orig = env.pop("LD_LIBRARY_PATH_ORIG")
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    elif "LD_LIBRARY_PATH" in env:
        kept = [
            seg
            for seg in env["LD_LIBRARY_PATH"].split(os.pathsep)
            if seg and not _is_meipass_segment(seg, meipass)
        ]
        if kept:
            env["LD_LIBRARY_PATH"] = os.pathsep.join(kept)
        else:
            env.pop("LD_LIBRARY_PATH", None)

    # Sanitize PATH if PyInstaller prepended _MEIPASS
    if "PATH" in env:
        kept_path = [
            seg
            for seg in env["PATH"].split(os.pathsep)
            if seg and not _is_meipass_segment(seg, meipass)
        ]
        if kept_path:
            env["PATH"] = os.pathsep.join(kept_path)

    # Clear PyInstaller-injected Python overrides so host python3 / tools work cleanly
    for key in ("PYTHONHOME", "PYTHONPATH"):
        val = env.get(key, "")
        if val and _is_meipass_segment(val, meipass):
            env.pop(key, None)

    return env


def find_ca_bundle() -> Optional[str]:
    """Locate a valid system or certifi CA certificate bundle file."""
    for path in SYSTEM_CA_BUNDLES:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    try:
        import certifi  # type: ignore

        cpath = certifi.where()
        if cpath and os.path.isfile(cpath):
            return cpath
    except ImportError:
        pass
    return None


def build_ssl_context() -> ssl.SSLContext:
    """Create a verified SSLContext using the host distro's CA bundle."""
    cafile = find_ca_bundle()
    if cafile:
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()
