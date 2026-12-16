# gAIben — Local Gamescope AI Assistant (Decky Loader Plugin)

**gAIben** is a privacy-first, 100% local AI assistant packaged as a **Decky Loader plugin** for SteamOS and Linux systems running **Gamescope** (including Steam Deck, Lenovo Legion Go / Go S / Go 2, ASUS ROG Ally / Ally X / Xbox Ally, CachyOS, Bazzite, and desktop Linux).

---

## Privacy Guarantees (Air-Gapped by Default)

- **100% Local Inference:** `llama-server` (`llama.cpp`) runs as an isolated low-priority child process (`Nice=15`, `ionice -c 3`) bound **strictly to `127.0.0.1:8181`** (never `0.0.0.0`).
- **100% Local Speech-to-Text & Wake Words:** Microphone audio is captured via PipeWire (`pw-record`) and processed locally via `whisper.cpp` (`whisper-cli`). Audio never leaves your device.
- **100% Local Text-to-Speech:** Spoken replies are synthesized locally via **Piper TTS** and played via `pw-play`.
- **Deny-by-Default Backend Permissions:** Every capability in `permissions.json` (`~/homebrew/settings/gAIben/permissions.json`) defaults to `false` (`require_confirmation` defaults to `true`) and is enforced in Python via `@require_permission(...)` before any command, audio capture, D-Bus call, or network request runs.
- **Zero Telemetry & Zero Outbound Traffic by Default:** No analytics, crash reporting, or background network requests. Outbound traffic only occurs if you explicitly click **Download** in Model Setup or explicitly enable the `internet_research` permission toggle.
- **Radical Transparency:** Every wake-word trigger, transcript, TTS utterance, captured frame metadata, exact `busctl`/`wpctl` command, and allowed/denied permission check is recorded in `~/homebrew/data/gAIben/audit_log.jsonl` and visible live in the QAM **Audit Log** tab.

### Verify Loopback-Only Binding
While `llama-server` is running, verify in a terminal that it listens only on `127.0.0.1:8181`:

```bash
ss -tlnp | grep 8181
# Expected output: LISTEN ... 127.0.0.1:8181 ... users:(("llama-server",...))
```

---

## Prerequisites (Arch / CachyOS)

Decky Loader runs sandboxed and cannot execute `sudo pacman` automatically. Install the optional native system packages you need before running first-time setup:

- **Local LLM** *(skip if using Google Gemini API)*:
  - AMD GPU: `sudo pacman -S ollama-rocm`
  - NVIDIA GPU: `sudo pacman -S ollama-cuda`
  - CPU-only: `sudo pacman -S ollama`
- **Push-to-Talk / Local Voice STT**:
  - `sudo pacman -S whisper-cpp ggml-vulkan`

*(gAIben automatically downloads Piper TTS, the fallback Piper voice, and the Whisper `base.en` model into `~/homebrew/data/gAIben/`.)*

---

## Installation (Decky Loader — Install Plugin from ZIP)

1. Build or download a release ZIP (see **Building a Release ZIP** below).
2. In Steam Gaming Mode, open the **Quick Access Menu (QAM)** → **Decky Loader** → **Settings (Gear Icon)** → **General** → enable **Developer Mode**.
3. Open the **Developer** tab in Decky Settings and select **Install Plugin from ZIP**.
4. Select `gAIben-v0.1.0.zip` and confirm installation.
5. Open **gAIben** in the QAM:
   - Go to **Model & Hardware Setup** to review your auto-detected hardware tier and click **Download Local Runtime & Recommended Model**.
   - Go to **Permissions** to opt into only the capabilities you want (e.g., `Microphone Access`, `Local Voice Output`, `Gamescope Control`).

---

## Hardware Auto-Detection & Performance Modes

On startup, `py_modules/hardware_detect.py` inspects `/sys/class/dmi/id/*`, `/proc/meminfo`, `/sys/class/drm/card*/device/mem_info_vram_total`, `nvidia-smi` (if present), and logical CPU threads without elevated privileges.

Supported handheld families are detected automatically:
- **Steam Deck:** `Jupiter` (LCD), `Galileo` (OLED)
- **Lenovo Legion Go:** `83E1` (Legion Go), `83L3` / `83N6` / `83Q2` / `83Q3` (Legion Go S), `83N0` / `83N1` (Legion Go 2)
- **ASUS ROG Ally:** `RC71L` / `ROG Ally`, `RC72LA` / `ROG Ally X`, `ROG Xbox Ally`
- **Desktop / Laptop Linux:** Labeled with DMI vendor & product name, distinguishing dedicated VRAM from unified APU memory.

You can keep **Auto** or override the mode anytime in **Model & Hardware Setup**:

| Mode | Target Hardware | Recommended Model | `llama-server` Flags | Idle Auto-Unload |
| :--- | :--- | :--- | :--- | :--- |
| **Feather** *(Ultra Lightweight)* | 16 GB handhelds (Steam Deck, base ROG Ally, 16 GB Legion Go) | `qwen3.5:0.8b` (or `qwen3.5:2b`) | `num_ctx: 1024`, CPU-only | 60 seconds |
| **Portable** *(Lightweight)* | 24–32 GB handhelds (ROG Ally X, 32 GB Legion Go S / Go 2) | `qwen3.5:2b` (or `gemma4:e2b`) | `num_ctx: 2048`, CPU-only | 120 seconds |
| **Balanced** *(Medium)* | Desktop/laptop with 8–12 GB dedicated VRAM | `qwen3.5:4b` (or `gemma4:e4b`, `qwen3.5:2b`) | `num_ctx: 4096`, GPU offload | Disabled (resident) |
| **Overdrive** *(Advanced)* | High-end desktop with 16 GB+ dedicated VRAM | `gemma4:e4b` (or `qwen3.5:4b`, `qwen3.5:9b`) | `num_ctx: 8192`, full GPU offload | Disabled (resident) |

---

## Push-to-Talk & Local Wake Words

- **Push-to-Talk (PTT):** Trigger via the **Push-to-Talk** button in the QAM or the `evdev` controller chord (`Steam + L4`). Requires `mic_access` enabled.
- **Local Wake Words:** Runs on a single low-priority background thread (`Nice=15`) using local VAD + `whisper.cpp` tiny phrase matching. Requires **both** `mic_access` and `wake_word_listening` enabled.
- All 6 wake words can be toggled individually in **Status & Voice** (with fuzzy/phonetic normalization for `"GabeN"` / `"Gabe N"` / `"Gaben"`):
  1. `Hey Steam`
  2. `Steam`
  3. `Computer`
  4. `Hey GabeN`
  5. `Hey Gabe`
  6. `Gabe`

When triggered, gAIben logs the matched wake word to the Audit Log, ducks game audio (if `audio_control` is enabled), transcribes your command locally, routes any Gamescope/system tool calls through the confirmation queue, and optionally speaks its reply via Piper TTS.

---

## Custom GabeN Piper Voice Model

gAIben ships with a clean local male Piper fallback voice option (`en_US-ryan-medium`). To use a custom GabeN-style Piper voice model, drop both the `.onnx` and `.onnx.json` files into:

```text
~/homebrew/data/gAIben/voices/gaben/
```

For example:
```text
~/homebrew/data/gAIben/voices/gaben/gaben.onnx
~/homebrew/data/gAIben/voices/gaben/gaben.onnx.json
```

gAIben automatically detects the pair in **Model & Hardware Setup** and uses it immediately for all TTS replies and the **Test gAIben Voice** button.

---

## Building a Release ZIP

```bash
pnpm install
./scripts/package_zip.sh
```

This builds `dist/` via `pnpm run build` and writes a clean release archive to `build/gAIben-v0.1.0.zip` containing `plugin.json`, `package.json`, `main.py`, `py_modules/`, `dist/`, and `LICENSE` (excluding `node_modules`, model weights, voice files, and caches).

## One-Command Beta Updates (Terminal)

To pull the latest commits, rebuild, reinstall into Decky Loader, and restart `plugin_loader` in one step from a terminal on your Linux PC:

```bash
./scripts/beta_update.sh
```

For non-dev beta installs, use Decky Loader's built-in **Install Plugin from ZIP** or **Testing Store**. You can verify the active installed version and git commit hash at the bottom of **Model Setup** in the QAM.

## UI Roadmap (Figma + MCP)

The current QAM uses a clean `@decky/ui` layout for beta testing, with all state/RPC logic decoupled into headless hooks (`src/hooks/`) and design tokens centralized in `src/styles/tokens.css`. This prepares the codebase for a planned **Ask Siri on macOS**-inspired floating, translucent, glowing UI designed in Figma and integrated via the Figma MCP server.

## Running Unit Tests

```bash
python3 -m unittest discover -s tests -p "test_*.py" -v
```
