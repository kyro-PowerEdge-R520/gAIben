"""Unit tests for gAIben core backend modules (hardware_detect, permissions, audit, actions, voice, llm)."""

from __future__ import annotations

import os
import tempfile
import unittest

from py_modules.actions import ActionRouter
from py_modules.audit import AuditLogger, redact_text
from py_modules.env_utils import build_ssl_context, clean_subprocess_env
from py_modules.hardware_detect import (
    HardwareInfo,
    MODE_PROFILES,
    detect_hardware,
    identify_device,
    recommend_mode,
    resolve_mode_profile,
)
from py_modules.llm_manager import (
    OLLAMA_HOST,
    OLLAMA_HOST_PORT,
    OLLAMA_PORT,
    LLMManager,
    detect_ollama_binary,
)
from py_modules.logger import init_logger, log_subprocess, read_recent_logs
from py_modules.permissions import (
    DEFAULT_PERMISSIONS,
    PermissionDeniedError,
    PermissionManager,
    require_permission,
)
from py_modules.setup_manager import CATALOG_BY_ID, select_release_asset_url
from py_modules.tts_pipeline import (
    normalize_for_speech,
    postprocess_tts_wav,
    sanitize_piper_config,
)
from py_modules.voice_pipeline import DEFAULT_WAKE_WORD_CONFIG, match_wake_word


class TestHardwareDetect(unittest.TestCase):
    def test_handheld_identification(self) -> None:
        self.assertEqual(identify_device("Jupiter", "Valve"), ("Steam Deck (LCD)", "steam_deck", True))
        self.assertEqual(identify_device("Galileo", "Valve"), ("Steam Deck (OLED)", "steam_deck", True))
        self.assertEqual(identify_device("83E1", "LENOVO"), ("Lenovo Legion Go", "legion_go", True))
        self.assertEqual(identify_device("83L3", "LENOVO"), ("Lenovo Legion Go S", "legion_go", True))
        self.assertEqual(identify_device("83N0", "LENOVO"), ("Lenovo Legion Go 2", "legion_go", True))
        self.assertEqual(identify_device("ROG Ally RC71L", "ASUSTeK"), ("ASUS ROG Ally", "rog_ally", True))
        self.assertEqual(identify_device("RC72LA", "ASUSTeK"), ("ASUS ROG Ally X", "rog_ally", True))
        self.assertEqual(identify_device("ROG Xbox Ally", "ASUSTeK"), ("ASUS ROG Xbox Ally", "rog_ally", True))

        name, family, is_hh = identify_device("MS-7D75", "Micro-Star International")
        self.assertFalse(is_hh)
        self.assertEqual(family, "desktop")
        self.assertIn("MS-7D75", name)

    def test_mode_recommendation_all_tiers(self) -> None:
        self.assertEqual(recommend_mode(True, 16.0, 1.0, False), "feather")
        self.assertEqual(recommend_mode(True, 24.0, 4.0, False), "portable")
        self.assertEqual(recommend_mode(True, 32.0, 4.0, False), "portable")
        self.assertEqual(recommend_mode(False, 32.0, 12.0, True), "balanced")
        self.assertEqual(recommend_mode(False, 64.0, 24.0, True), "overdrive")

    def test_detect_hardware_from_mock_sysfs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prod = os.path.join(tmp, "product_name")
            vend = os.path.join(tmp, "sys_vendor")
            mem = os.path.join(tmp, "meminfo")
            with open(prod, "w", encoding="utf-8") as f:
                f.write("Galileo\n")
            with open(vend, "w", encoding="utf-8") as f:
                f.write("Valve\n")
            with open(mem, "w", encoding="utf-8") as f:
                f.write("MemTotal:       16384000 kB\n")

            hw = detect_hardware(
                dmi_product_path=prod,
                dmi_vendor_path=vend,
                meminfo_path=mem,
                drm_glob=os.path.join(tmp, "none*"),
                allow_nvidia_smi=False,
            )
            self.assertEqual(hw.device_name, "Steam Deck (OLED)")
            self.assertTrue(hw.is_handheld)
            self.assertAlmostEqual(hw.ram_gb, 15.6, places=1)
            self.assertEqual(hw.recommended_mode, "feather")

            self.assertEqual(resolve_mode_profile("auto", hw).id, "feather")
            self.assertEqual(resolve_mode_profile("overdrive", hw).id, "overdrive")


class TestPermissionsAndAudit(unittest.TestCase):
    def test_deny_by_default_and_wake_word_dependency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            pm = PermissionManager(tmp, audit_logger=audit)

            perms = pm.get_all()
            for key, expected in DEFAULT_PERMISSIONS.items():
                self.assertEqual(perms[key], expected)
                if key != "require_confirmation":
                    self.assertFalse(perms[key])

            # Enabling wake_word_listening without mic_access must be denied
            with self.assertRaises(PermissionDeniedError):
                pm.set_permission("wake_word_listening", True)

            pm.set_permission("mic_access", True)
            pm.set_permission("wake_word_listening", True)
            self.assertTrue(pm.is_enabled("wake_word_listening"))

            # Disabling mic_access must automatically disable wake_word_listening
            pm.set_permission("mic_access", False)
            self.assertFalse(pm.is_enabled("wake_word_listening"))

            # Reload from disk preserves settings
            pm2 = PermissionManager(tmp, audit_logger=audit)
            self.assertFalse(pm2.is_enabled("mic_access"))
            self.assertTrue(pm2.is_enabled("require_confirmation"))

    def test_require_permission_decorator(self) -> None:
        class DummyService:
            def __init__(self, pm: PermissionManager) -> None:
                self.permissions = pm

            @require_permission("gamescope_control")
            def change_fps(self, fps: int) -> int:
                return fps

        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            pm = PermissionManager(tmp, audit_logger=audit)
            svc = DummyService(pm)

            with self.assertRaises(PermissionDeniedError):
                svc.change_fps(40)

            pm.set_permission("gamescope_control", True)
            self.assertEqual(svc.change_fps(40), 40)

            events = audit.get_events(category="permission")
            statuses = [e["status"] for e in events]
            self.assertIn("denied", statuses)
            self.assertIn("allowed", statuses)

    def test_audit_ring_buffer_redaction_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp, max_events=5)
            self.assertEqual(redact_text("/home/deck/secret.txt"), "~/secret.txt")
            self.assertEqual(redact_text("/Users/kyro/file.txt"), "~/file.txt")
            self.assertIn("[REDACTED]", redact_text("Authorization: Bearer abc123xyz"))

            for i in range(8):
                audit.log_event(
                    category="action",
                    action=f"op_{i}",
                    status="ok",
                    details={"path": "/home/deck/homebrew/test"},
                )

            events = audit.get_events()
            self.assertEqual(len(events), 5)
            self.assertEqual(events[0]["action"], "op_7")
            self.assertEqual(events[0]["details"]["path"], "~/homebrew/test")

            audit.clear()
            self.assertEqual(len(audit.get_events()), 0)


class TestActionsVoiceAndLLM(unittest.TestCase):
    def test_confirmation_queue_and_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            pm = PermissionManager(tmp, audit_logger=audit)
            router = ActionRouter(pm, audit_logger=audit)

            # With require_confirmation=True (default), actions are queued
            res = router.propose_action("set_gamescope_fps", {"fps": 40})
            self.assertTrue(res["ok"])
            self.assertTrue(res["queued"])
            self.assertEqual(len(router.get_pending_actions()), 1)

            # Approving while gamescope_control=False must be denied by backend
            action_id = res["pending_action"]["id"]
            exec_res = router.approve_action(action_id)
            self.assertFalse(exec_res["ok"])
            self.assertTrue(exec_res.get("denied"))

            # Bounds validation when permission is enabled
            pm.set_permission("gamescope_control", True)
            pm.set_permission("require_confirmation", False)
            bad = router.execute_tool("set_gamescope_fps", {"fps": 999})
            self.assertFalse(bad["ok"])
            self.assertIn("out of valid bounds", bad["error"])

    def test_wake_word_fuzzy_matching(self) -> None:
        enabled = dict(DEFAULT_WAKE_WORD_CONFIG)
        enabled["Gabe"] = True
        enabled["Computer"] = True
        enabled["Steam"] = True

        self.assertEqual(match_wake_word("Hey Gabe N cap fps to 40", enabled), ("Hey GabeN", "cap fps to 40"))
        self.assertEqual(match_wake_word("hey, gaben! lower volume", enabled), ("Hey GabeN", "lower volume"))
        self.assertEqual(match_wake_word("Hey Steam enable FSR", enabled), ("Hey Steam", "enable fsr"))
        self.assertEqual(match_wake_word("Computer what is my battery", enabled), ("Computer", "what is my battery"))
        self.assertEqual(match_wake_word("random gameplay chatter", enabled), (None, ""))

    def test_llm_command_binds_strictly_loopback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            llm = LLMManager(audit_logger=audit, runtime_dir=tmp)
            cmd, env = llm.build_serve_command("/usr/bin/ollama")
            self.assertIn("serve", cmd)
            self.assertEqual(OLLAMA_HOST, "127.0.0.1")
            self.assertEqual(OLLAMA_PORT, 11434)
            self.assertEqual(env["OLLAMA_HOST"], OLLAMA_HOST_PORT)
            self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:11434")
            self.assertNotIn("0.0.0.0", env["OLLAMA_HOST"])

            # Verify tier keep_alive values and <=9B Qwen 3.5 / Gemma 4 default tags
            self.assertEqual(MODE_PROFILES["feather"].ollama_keep_alive, "60s")
            self.assertEqual(MODE_PROFILES["feather"].recommended_model_id, "qwen3.5:0.8b")
            self.assertEqual(MODE_PROFILES["portable"].ollama_keep_alive, "120s")
            self.assertEqual(MODE_PROFILES["portable"].recommended_model_id, "qwen3.5:2b")
            self.assertEqual(MODE_PROFILES["balanced"].ollama_keep_alive, "-1")
            self.assertEqual(MODE_PROFILES["balanced"].recommended_model_id, "qwen3.5:4b")
            self.assertEqual(MODE_PROFILES["overdrive"].ollama_keep_alive, "-1")
            self.assertEqual(MODE_PROFILES["overdrive"].recommended_model_id, "gemma4:e4b")

            # Verify plugin-local ollama detection works when placed in runtime_dir/bin/ollama
            local_bin_dir = os.path.join(tmp, "bin")
            os.makedirs(local_bin_dir, exist_ok=True)
            fake_ollama = os.path.join(local_bin_dir, "ollama")
            with open(fake_ollama, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\n")
            os.chmod(fake_ollama, 0o755)
            path, source = detect_ollama_binary(tmp)
            self.assertIsNotNone(path)
            self.assertIn(source, ("system", "plugin_local"))


class TestEnvUtilsAndReset(unittest.TestCase):
    def test_clean_subprocess_env_strips_pyinstaller_ld_library_path(self) -> None:
        polluted = {
            "PATH": "/tmp/_MEI0000f1ec6iFmaH:/usr/local/bin:/usr/bin",
            "LD_LIBRARY_PATH": "/tmp/_MEI0000f1ec6iFmaH:/usr/lib",
            "PYTHONHOME": "/tmp/_MEI0000f1ec6iFmaH",
        }
        cleaned = clean_subprocess_env(polluted)
        self.assertEqual(cleaned["LD_LIBRARY_PATH"], "/usr/lib")
        self.assertEqual(cleaned["PATH"], "/usr/local/bin:/usr/bin")
        self.assertNotIn("PYTHONHOME", cleaned)

        # Restores LD_LIBRARY_PATH_ORIG when set by PyInstaller
        with_orig = {
            "LD_LIBRARY_PATH": "/tmp/_MEI12345",
            "LD_LIBRARY_PATH_ORIG": "",
        }
        cleaned2 = clean_subprocess_env(with_orig)
        self.assertNotIn("LD_LIBRARY_PATH", cleaned2)
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", cleaned2)

    def test_build_ssl_context_and_permissions_reset(self) -> None:
        import ssl

        ctx = build_ssl_context()
        self.assertIsInstance(ctx, ssl.SSLContext)

        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            pm = PermissionManager(tmp, audit_logger=audit)
            pm.set_permission("mic_access", True)
            pm.set_permission("gamescope_control", True)
            pm.set_permission("require_confirmation", False)

            reset = pm.reset_all()
            self.assertFalse(reset["mic_access"])
            self.assertFalse(reset["gamescope_control"])
            self.assertFalse(reset["cloud_llm"])
            self.assertTrue(reset["require_confirmation"])

    def test_cloud_llm_gate_and_gemini_key_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = AuditLogger(tmp)
            pm = PermissionManager(tmp, audit_logger=audit)
            llm = LLMManager(audit_logger=audit, runtime_dir=tmp, permissions=pm)

            # cloud_llm defaults to False and must block Gemini API calls
            self.assertFalse(pm.is_enabled("cloud_llm"))
            with self.assertRaises(PermissionDeniedError):
                llm.chat_completion(
                    user_message="Hello",
                    provider="gemini",
                    gemini_api_key="AIzaSyFakeTestKey1234567890abcdef",
                )
            with self.assertRaises(PermissionDeniedError):
                llm.test_gemini_connection("AIzaSyFakeTestKey1234567890abcdef")

            # Audit log must redact AIza... Gemini keys
            fake_key = "AIzaSyFakeTestKey1234567890abcdef"
            audit.log_event(
                category="llm",
                action="test_redaction",
                status="error",
                details={"error": f"Failed with key {fake_key}"},
            )
            latest = audit.get_events(limit=1)[0]
            self.assertNotIn(fake_key, latest["details"]["error"])
            self.assertIn("[REDACTED_API_KEY]", latest["details"]["error"])

    def test_release_asset_matcher_for_ollama_and_piper(self) -> None:
        ollama_pattern = CATALOG_BY_ID["ollama-runtime"].asset_pattern
        ollama_assets = [
            {"name": "ollama-linux-amd64-mlx.tar.zst", "browser_download_url": "https://example.com/mlx.tar.zst"},
            {"name": "ollama-linux-amd64-rocm.tar.zst", "browser_download_url": "https://example.com/rocm.tar.zst"},
            {"name": "ollama-linux-amd64.tar.zst", "browser_download_url": "https://example.com/ollama-linux-amd64.tar.zst"},
        ]
        self.assertEqual(
            select_release_asset_url(ollama_assets, ollama_pattern),
            "https://example.com/ollama-linux-amd64.tar.zst",
        )
        # Also supports .tgz
        self.assertEqual(
            select_release_asset_url(
                [{"name": "ollama-linux-amd64.tgz", "browser_download_url": "https://example.com/ollama.tgz"}],
                ollama_pattern,
            ),
            "https://example.com/ollama.tgz",
        )

        piper_pattern = CATALOG_BY_ID["bin-piper"].asset_pattern
        piper_assets = [
            {"name": "piper_linux_aarch64.tar.gz", "browser_download_url": "https://example.com/arm64.tar.gz"},
            {"name": "piper_linux_x86_64.tar.gz", "browser_download_url": "https://example.com/piper_linux_x86_64.tar.gz"},
        ]
        self.assertEqual(
            select_release_asset_url(piper_assets, piper_pattern),
            "https://example.com/piper_linux_x86_64.tar.gz",
        )

    def test_diagnostic_logger_and_subprocess_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = init_logger(log_dir=tmp)
            self.assertEqual(log_path, os.path.join(tmp, "logs.log"))

            log_subprocess(
                tag="piper_test",
                cmd=["/usr/bin/false", "--key", "AIzaSySecretLoggerKey999999999999"],
                cwd=tmp,
                env={"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/tmp/piper"},
                returncode=1,
                stdout="out_line",
                stderr="error with AIzaSySecretLoggerKey999999999999",
            )
            recent = read_recent_logs(lines=40)
            self.assertEqual(recent["path"], log_path)
            joined = "\n".join(recent["lines"])
            self.assertIn("[subprocess:piper_test]", joined)
            self.assertIn("rc=1", joined)
            self.assertIn("out_line", joined)
            self.assertNotIn("AIzaSySecretLoggerKey999999999999", joined)
            self.assertIn("[REDACTED_API_KEY]", joined)

    def test_piper_config_sanitizer_and_xdg_runtime_dir(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = os.path.join(tmp, "en_US-ryan-medium.onnx.json")
            raw_cfg = {
                "audio": {"sample_rate": 22050},
                "phoneme_id_map": {
                    "_": [0],
                    "a": [14],
                    "ɪ": [74],
                    "aɪ": [161],
                    "tʃ": [162],
                    " ": [3],
                },
            }
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(raw_cfg, f, ensure_ascii=False)

            stripped = sanitize_piper_config(cfg_path)
            self.assertEqual(stripped, 2)

            with open(cfg_path, "r", encoding="utf-8") as f:
                cleaned = json.load(f)
            pmap = cleaned["phoneme_id_map"]
            self.assertNotIn("aɪ", pmap)
            self.assertNotIn("tʃ", pmap)
            self.assertEqual(pmap["a"], [14])
            self.assertEqual(pmap["ɪ"], [74])
            self.assertEqual(pmap["_"], [0])
            self.assertEqual(pmap[" "], [3])

            # Second pass should strip 0 keys
            self.assertEqual(sanitize_piper_config(cfg_path), 0)

            # Verify XDG_RUNTIME_DIR is populated when unset
            env = clean_subprocess_env(
                base_env={"PATH": "/usr/bin"},
                runtime_dir=tmp,
                dir_exists=lambda p: p.startswith("/run/user/"),
            )
            self.assertTrue(env.get("XDG_RUNTIME_DIR", "").startswith("/run/user/"))

            # Verify gAIben -> Gaben speech normalization
            self.assertEqual(
                normalize_for_speech("Hello from gAIben and GAIBEN!"),
                "Hello from Gaben and Gaben!",
            )

    def test_wav_peak_normalization_and_lead_in_silence(self) -> None:
        import array
        import wave

        with tempfile.TemporaryDirectory() as tmp:
            wav_path = os.path.join(tmp, "quiet.wav")
            sample_rate = 22050
            orig_samples = array.array("h", [0, 5000, -5000, 2500, -2500] * 40)
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                wf.writeframes(orig_samples.tobytes())

            res = postprocess_tts_wav(wav_path, lead_in_ms=350, target_peak=31129, max_gain=4.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["original_peak"], 5000)
            self.assertEqual(res["gain"], 4.0)

            with wave.open(wav_path, "rb") as wf:
                expected_lead = int(sample_rate * 350 / 1000)
                self.assertEqual(wf.getnframes(), expected_lead + len(orig_samples))
                out = array.array("h")
                out.frombytes(wf.readframes(wf.getnframes()))

            # Leading 350ms is pure silence
            self.assertTrue(all(s == 0 for s in out[:expected_lead]))
            # Quiet samples boosted 4x (5000 -> 20000) without overflowing int16
            body = out[expected_lead:]
            self.assertEqual(max(abs(s) for s in body), 20000)
            self.assertTrue(all(-32768 <= s <= 32767 for s in body))


if __name__ == "__main__":
    unittest.main()
