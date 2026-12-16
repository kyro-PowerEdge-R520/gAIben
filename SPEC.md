# Master Build Specification: gAIben — Local Gamescope AI Assistant (Decky Loader Plugin)

## 1. Role & Objective
You are an expert Linux systems engineer, Python backend developer, and React/TypeScript frontend developer. Your task is to build **gAIben**, a complete, privacy-first, local AI assistant packaged as a **Decky Loader plugin** for SteamOS and Linux systems running **Gamescope** (including CachyOS, Steam Deck, Legion Go / Go S, and ROG Ally).

gAIben allows the user to trigger voice commands (via Push-to-Talk or local wake words), receive proactive gaming suggestions, execute real Gamescope/system actions, and hear spoken responses in a local **GabeN-style TTS voice**—while remaining **100% transparent, strictly local by default, hardware-aware, and governed by a deny-by-default permission checklist enforced in the Python backend**.

---

## 2. Hard Non-Negotiable Constraints
1. **Strict Template Compliance:**
   - Build strictly on top of the existing `SteamDeckHomebrew/decky-plugin-template` repository structure.
   - Use **`@decky/ui`** and **`@decky/api`** exclusively in the frontend. **NEVER** import or reference deprecated `decky-frontend-lib` or `decky-frontend-lib` types.
   - Keep `plugin.json` (name: `gAIben`), `package.json` build scripts, and `rollup.config.js` intact and valid for `pnpm run build`.
   - Keep the Python backend in `main.py` (with modular helper files inside a `py_modules/` directory) and the Quick Access Menu (QAM) frontend in `src/index.tsx` (with components in `src/components/`).
2. **Strict Local-First & Air-Gapped by Default:**
   - All LLM inference must run locally via `llama.cpp` (`llama-server`) bound strictly to `127.0.0.1:8181` (NEVER `0.0.0.0`).
   - All speech-to-text (STT) must run locally via `whisper.cpp` (`whisper-cli`).
   - All wake-word detection must run 100% locally (via `openWakeWord` ONNX models or a lightweight local VAD + `whisper.cpp` tiny trigger) with zero cloud audio streaming.
   - All text-to-speech (TTS) must run locally via **Piper TTS** (`piper` binary) using a local `.onnx` voice model (supporting a user-supplied custom GabeN `.onnx` + `.onnx.json` model dropped into `decky.DECKY_PLUGIN_RUNTIME_DIR/voices/gaben/`, with a clean local male fallback voice).
   - Zero telemetry, zero analytics, zero crash reporting, and **zero outbound network requests** unless the user explicitly enables the `internet_research` permission toggle or triggers the manual first-run model download.
   - Never embed the LLM runtime inside Decky's Python process. Manage `llama-server` as an isolated child/user-systemd process (`Nice=15`, `IOSchedulingClass=idle`) so inference never crashes Decky Loader or causes frame-time spikes.
3. **Backend-Enforced Deny-by-Default Permissions:**
   - Every capability must be gated by a persistent `permissions.json` file stored in `decky.DECKY_PLUGIN_SETTINGS_DIR`.
   - **Every permission MUST default to `false`.**
   - Enforce permission checks inside `main.py` via a centralized Python decorator/gate **before** executing any tool call, shell command, D-Bus call, audio capture/playback, or network request. Never rely on frontend-only checks.
4. **Radical Transparency:**
   - Maintain a structured **Audit Log** (`audit_log.jsonl` in `decky.DECKY_PLUGIN_RUNTIME_DIR` + an in-memory ring buffer of the last 100 events) recording every wake-word trigger, voice transcript, TTS utterance, captured frame metadata, LLM tool call, exact shell/`busctl`/`wpctl` command executed, and every allowed or denied permission check.
   - Support an **"Ask Before Executing"** confirmation mode (enabled by default) where destructive or state-changing actions appear as a one-tap confirmation card in the QAM before running.

---

## 3. Hardware Auto-Detection & Performance Modes

Implement `py_modules/hardware_detect.py` to inspect the host automatically on startup (no elevated privileges required) and allow manual override in the QAM (`auto`, `feather`, `portable`, `balanced`, `overdrive`):

### Detection Algorithm
1. **Device / Handheld Identification:** Read `/sys/class/dmi/id/product_name` and `/sys/class/dmi/id/sys_vendor` (gracefully handling missing files):
   - **Steam Deck:** `Jupiter` (LCD), `Galileo` (OLED)
   - **Lenovo Legion Go family:** `83E1` (Legion Go), `83L3` / `83N6` / `83Q2` / `83Q3` (Legion Go S), `83N0` / `83N1` (Legion Go 2)
   - **ASUS ROG Ally family:** `RC71L` / `ROG Ally`, `RC72LA` / `ROG Ally X`, `ROG Xbox Ally`
   - **Generic Desktop / Laptop:** Anything else (labeled with vendor/product name).
2. **RAM & VRAM Detection:**
   - Parse `/proc/meminfo` (`MemTotal`) for total system RAM in GB.
   - Check `/sys/class/drm/card*/device/mem_info_vram_total` (AMD/Intel) and optionally `nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits` (NVIDIA, if present) to detect **dedicated VRAM** vs. **unified APU memory**.
   - Count logical CPU threads (`os.cpu_count()`).

### Mode Mapping (`auto` selects based on detected hardware; user can override anytime)
| Mode | Target Hardware | Recommended Model | `llama-server` Flags | Idle Auto-Unload |
| :--- | :--- | :--- | :--- | :--- |
| **Feather** *(Ultra Lightweight)* | 16 GB handhelds (Steam Deck, base ROG Ally, 16 GB Legion Go) | Qwen 3.5 0.8B / 2B (Q4_K_M) | `-ngl 0 -t 2 -c 1024` (CPU-only) | 60 seconds |
| **Portable** *(Lightweight)* | 24–32 GB handhelds (ROG Ally X, 32 GB Legion Go S / Go 2) | Gemma 4 E2B (Q4_0) or Qwen 3.5 4B | `-ngl 0 -t 4 -c 2048` (CPU-only) | 120 seconds |
| **Balanced** *(Medium)* | Desktop/laptop with 8–12 GB dedicated VRAM | Gemma 4 E4B (Q4_0) or Qwen 3.5 4B | `-ngl 99 -c 4096` (GPU offload) | Disabled (resident) |
| **Overdrive** *(Advanced)* | High-end desktop with 16 GB+ dedicated VRAM | Qwen 3.5 9B or Gemma 4 E4B (Q8_0) + vision | `-ngl 99 -c 8192` (Full GPU offload) | Disabled (resident) |

---

## 4. Wake Words & Voice Activation

Support both **Push-to-Talk** (`evdev` controller chord, e.g., `Steam + L4`, plus a QAM button) and **Local Wake-Word Detection** (gated by BOTH `mic_access` and `wake_word_listening`):
- Supported wake words (individually toggleable in the QAM, with fuzzy/phonetic normalization for "GabeN" / "Gabe N" / "Gaben"):
  1. `Hey Steam`
  2. `Steam`
  3. `Computer`
  4. `Hey GabeN`
  5. `Hey Gabe`
  6. `Gabe`
- Run wake-word listening on a single low-priority background thread (`Nice=15`) using local `openWakeWord` (or lightweight local VAD + `whisper.cpp` tiny phrase matching) so it never touches the network or steals GPU cycles.
- On wake-word detection: log the matched wake word to the Audit Log, duck game audio (if `audio_control` is enabled), record the following command until silence (VAD), transcribe via `whisper.cpp`, and route to `llama-server`.

---

## 5. Architecture & File Layout

Organize the repository cleanly:
- `plugin.json` — Plugin metadata (`name: "gAIben"`, author, flags, publish info).
- `main.py` — Decky plugin entry point (`Plugin` class), RPC methods exposed to the frontend, lifecycle hooks (`_main`, `_unload`).
- `py_modules/`
  - `hardware_detect.py` — Host DMI, RAM, VRAM, and CPU detector + mode recommender (`auto`, `feather`, `portable`, `balanced`, `overdrive`).
  - `permissions.py` — `permissions.json` manager, deny-by-default schema, and `@require_permission("...")` decorator.
  - `audit.py` — Thread-safe audit logger (ring buffer + JSONL persistence + redaction of any sensitive paths).
  - `llm_manager.py` — Manages the local `llama-server` sidecar (`127.0.0.1:8181`) using flags from the active hardware mode, handles idle auto-unload timers, health checks, OpenAI-compatible `/v1/chat/completions` calls with JSON tool definitions, and an optional **gAIben Persona** toggle (concise, calm, dry deadpan wit so responses stay short and don't ramble over gameplay).
  - `voice_pipeline.py` — `evdev` controller chord push-to-talk listener, local wake-word listener (`Hey Steam`, `Steam`, `Computer`, `Hey GabeN`, `Hey Gabe`, `Gabe`), PipeWire mic recording (`pw-record`), PipeWire game audio ducking (`wpctl`), and `whisper.cpp` transcription.
  - `tts_pipeline.py` — Local **Piper TTS** engine that synthesizes gAIben's responses to a temporary WAV file and plays them via `pw-play` while temporarily ducking game audio (if `audio_control` is enabled). Automatically loads a custom GabeN voice model from `decky.DECKY_PLUGIN_RUNTIME_DIR/voices/gaben/` (`.onnx` + `.onnx.json`) when present, falling back to a default local Piper male voice if not yet installed.
  - `vision_capture.py` — On-demand single-frame capture from the `gamescope` PipeWire video node via GStreamer (`gst-launch-1.0 pipewiresrc`), immediately releasing the stream after grabbing 1 frame.
  - `actions.py` — Tool-calling action router mapping validated LLM tool calls to `gamescope-dbus` (`busctl`), PipeWire (`wpctl`), and optional sandboxed internet research.
  - `setup_manager.py` — Transparent first-run downloader that fetches `llama-server`, `whisper.cpp`, `piper`, a fallback Piper voice, and the GGUF model matching the selected hardware mode into `decky.DECKY_PLUGIN_RUNTIME_DIR` with progress reporting and SHA256 verification.
- `src/`
  - `index.tsx` — Main QAM plugin registration (`definePlugin`) for **gAIben** and tabbed/sectioned navigation.
  - `api.ts` — Strongly typed `@decky/api` `callable` wrappers for every `main.py` method.
  - `components/StatusAndVoice.tsx` — Sidecar status indicator, detected hardware badge, Push-to-Talk button, active wake-word toggles (`Hey Steam`, `Steam`, `Computer`, `Hey GabeN`, `Hey Gabe`, `Gabe`), live transcript box, pending action confirmation cards, and a "Test gAIben Voice" button.
  - `components/SuggestionsPanel.tsx` — Context-aware proactive suggestions (reads active Steam AppID & basic system stats) with one-tap apply buttons.
  - `components/PermissionsChecklist.tsx` — Granular permission toggles with clear plain-English explanations and warnings.
  - `components/AuditLogView.tsx` — Scrollable, filterable live log of every wake-word trigger, action, command, TTS utterance, and blocked permission attempt, plus a "Clear Log" button.
  - `components/ModelSetupView.tsx` — Hardware Profile selector (`Auto` / `Feather` / `Portable` / `Balanced` / `Overdrive`) displaying detected device + RAM/VRAM, local LLM selector, Piper voice selector (shows whether custom GabeN `.onnx` voice is detected + folder path to drop it in), download progress bar, and `llama-server` start/stop controls.

---

## 6. Permission Checklist Schema (`permissions.json`)

All capability flags MUST default to `false`:

    {
      "mic_access": false,
      "wake_word_listening": false,
      "tts_output": false,
      "screen_vision": false,
      "gamescope_control": false,
      "audio_control": false,
      "system_telemetry": false,
      "internet_research": false,
      "require_confirmation": true
    }

- `mic_access`: Allows PipeWire microphone capture and `whisper.cpp` transcription.
- `wake_word_listening`: Allows passive local listening for enabled wake words (`Hey Steam`, `Steam`, `Computer`, `Hey GabeN`, `Hey Gabe`, `Gabe`). Requires `mic_access` to also be `true`.
- `tts_output`: Allows local Piper TTS voice synthesis and PipeWire audio playback for gAIben's spoken replies.
- `screen_vision`: Allows grabbing a single frame from the `gamescope` PipeWire node when the user asks a visual question.
- `gamescope_control`: Allows runtime `gamescope-dbus` calls (FPS cap, FSR toggle, sharpness, HDR).
- `audio_control`: Allows `wpctl` volume adjustments and automatic game-audio ducking while listening or speaking.
- `system_telemetry`: Allows reading active Steam AppID, CPU/GPU temps, and battery/power draw for proactive suggestions.
- `internet_research`: Allows outbound HTTP requests for deeper game/walkthrough research. **UI MUST display a prominent warning** that enabling this allows search queries to leave the device.
- `require_confirmation`: Defaults to `true`. When `true`, LLM-proposed actions are queued as pending cards in the QAM instead of executing immediately.

---

## 7. LLM Tool-Calling Schema
Configure the system prompt and OpenAI-compatible `tools` array for `llama-server` (`127.0.0.1:8181`) with strict, minimal JSON schemas:
1. `set_gamescope_fps(fps: int)` — Requires `gamescope_control`.
2. `set_gamescope_fsr(enabled: bool, sharpness: int)` — Requires `gamescope_control`.
3. `set_gamescope_hdr(enabled: bool)` — Requires `gamescope_control`.
4. `set_volume(target: "game" | "master", level_percent: int)` — Requires `audio_control`.
5. `capture_screen_context(question: str)` — Requires `screen_vision`.
6. `web_research(query: str)` — Requires `internet_research`.

Every tool handler MUST validate argument bounds (e.g., FPS between 15 and 240, volume between 0 and 100) and pass commands as argument lists (`subprocess.run([...], shell=False)`)—**NEVER** `shell=True`.

---

## 8. Phased Execution Plan

Execute the build in these exact phases. After completing each phase, run linters/typechecks (`pnpm run build` / `python3 -m py_compile`) and report what was verified before proceeding to the next phase.

### Phase 1: Core Skeleton, Hardware Auto-Detect, Permission Gate & Audit Log
- Update `plugin.json` for **gAIben**.
- Implement `py_modules/hardware_detect.py`, `py_modules/permissions.py`, and `py_modules/audit.py`.
- Wire `main.py` with Decky RPC methods to fetch detected hardware + active mode, get/set permissions, fetch/clear the audit log, and return plugin health.
- Build `src/api.ts`, `src/components/PermissionsChecklist.tsx`, `src/components/AuditLogView.tsx`, and `src/index.tsx` using `@decky/ui`.
- Verify `pnpm run build` succeeds cleanly with zero TypeScript or Rollup errors.

### Phase 2: Local Inference Sidecar (`llama-server`) & Model Setup
- Implement `py_modules/llm_manager.py` to spawn/monitor `llama-server` strictly on `127.0.0.1:8181` with `Nice=15`, applying the flags and idle auto-unload rules from the active hardware mode (`feather` / `portable` / `balanced` / `overdrive`), handling `/v1/chat/completions` requests with tool calling, and including the optional **gAIben Persona** toggle.
- Implement `py_modules/setup_manager.py` for transparent downloading and SHA256 verification of `llama-server`, `whisper.cpp`, `piper`, a fallback Piper voice, and GGUF models matching the 4 tiers into `decky.DECKY_PLUGIN_RUNTIME_DIR`.
- Build `src/components/ModelSetupView.tsx` (including the Hardware Profile selector, detected specs readout, and custom GabeN `.onnx` voice detector).

### Phase 3: Action Router, Gamescope Control & Proactive Suggestions
- Implement `py_modules/actions.py` with all 6 tool handlers decorated by `@require_permission(...)` and logged via `audit.py`.
- Add the confirmation queue for `require_confirmation: true` so the user can approve or reject proposed actions from the QAM.
- Implement active Steam AppID / basic telemetry reading (gated by `system_telemetry`) and `src/components/SuggestionsPanel.tsx`.

### Phase 4: Push-to-Talk, Wake Words, Local GabeN TTS & Zero-Hook Vision
- Implement `py_modules/voice_pipeline.py` with both `evdev` push-to-talk (configurable controller chord + QAM button) and local wake-word listening for `Hey Steam`, `Steam`, `Computer`, `Hey GabeN`, `Hey Gabe`, and `Gabe`, plus `pw-record`, `wpctl` audio ducking, and `whisper.cpp` transcription—strictly gated by `mic_access`, `wake_word_listening`, and `audio_control`.
- Implement `py_modules/tts_pipeline.py` using local `piper` + `pw-play` (gated by `tts_output`, with optional `audio_control` ducking) to speak gAIben's replies using the custom GabeN `.onnx` voice model when present.
- Implement `py_modules/vision_capture.py` for single-frame PipeWire capture from `gamescope`—strictly gated by `screen_vision`.
- Build `src/components/StatusAndVoice.tsx` (including the detected hardware badge, wake-word toggles, and "Test gAIben Voice" button) and connect everything in `src/index.tsx`.

### Phase 5: Packaging, Docs & Verification
- Write a clear `README.md` explaining:
  - How to install **gAIben** via Decky Loader's **Install Plugin from ZIP** (Developer Mode).
  - How the 4 hardware modes (`Feather`, `Portable`, `Balanced`, `Overdrive`) and `Auto` detection work across Steam Deck, Legion Go / Go S, ROG Ally, and desktop Linux.
  - How Push-to-Talk and the 6 local wake words work.
  - Where to drop a custom GabeN Piper `.onnx` + `.onnx.json` voice model (`~/homebrew/data/gAIben/voices/gaben/`).
  - Exact privacy guarantees and how to verify `llama-server` is bound only to `127.0.0.1`.
- Add a packaging script (`scripts/package_zip.sh`) that builds the frontend and bundles `plugin.json`, `main.py`, `py_modules/`, `dist/`, and `LICENSE` into a clean release ZIP without including model weights or voice files.
- Run a final build check (`pnpm run build` + Python syntax/unit tests for `hardware_detect.py`, the permission gate, and the audit logger) and summarize any remaining manual testing steps needed on live SteamOS/Gamescope hardware.

---

## 9. Planned UI Overhaul Architecture (Figma + MCP)
- **Target Aesthetic:** Floating, translucent, subtly glowing minimal UI modeled after **Ask Siri on macOS**, designed in Figma and integrated via the Figma MCP server once core backend features are battle-tested.
- **Decoupled Frontend Layers:**
  - All state, polling, and `@decky/api` RPC orchestration live in headless hooks under `src/hooks/` (`useGaibenStatus`, `usePermissions`, `useModelSetup`, `useAuditLog`, `useSuggestions`).
  - All visual tokens (colors, borders, radii, blur, spacing) are centralized in `src/styles/tokens.css` so Figma design variables can be dropped in with minimal refactoring.
- **Beta Testing Workflow:** `scripts/beta_update.sh` enables one-step terminal pull/build/install/reload cycles during development (while Decky Loader's built-in ZIP/URL installer handles end-user beta installs), and `ModelSetupView.tsx` displays the installed version + short commit hash from `build_info.json`.
- **Prerequisites (Arch / CachyOS):**
  - Local LLM (skip if using Gemini API): `sudo pacman -S ollama-rocm` (AMD) / `ollama-cuda` (NVIDIA) / `ollama` (CPU).
  - Push-to-Talk / Voice (STT): `sudo pacman -S whisper-cpp ggml-vulkan`.
