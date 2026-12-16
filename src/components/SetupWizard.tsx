import { FC, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  TextField,
  ToggleField,
} from "@decky/ui";
import { completeSetup, PermissionKey } from "../api";
import { useModelSetup } from "../hooks/useModelSetup";
import { usePermissions } from "../hooks/usePermissions";
import { DownloadProgressBar } from "./DownloadProgressBar";

interface SetupWizardProps {
  onComplete: () => void;
}

const PROVIDER_OPTIONS = [
  { data: "ollama", label: "Local (Ollama — 100% Air-Gapped)" },
  { data: "gemini", label: "Cloud (Google Gemini API — 0 Local VRAM)" },
];

const MODE_OPTIONS = [
  { data: "auto", label: "Auto (Recommended)" },
  { data: "feather", label: "Feather — 16 GB Handheld" },
  { data: "portable", label: "Portable — 24-32 GB Handheld" },
  { data: "balanced", label: "Balanced — 8-12 GB VRAM" },
  { data: "overdrive", label: "Overdrive — 16 GB+ VRAM" },
];

const DEFAULT_GEMINI_MODELS = [
  { data: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash-Lite (Fastest / Low-Cost)" },
  { data: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen (Balanced Default)" },
  { data: "gemini-4-neon", label: "Gemini 4 Neon (Deep Reasoning)" },
];

const QUICK_PERMS: { key: PermissionKey; label: string; desc: string }[] = [
  {
    key: "require_confirmation",
    label: "Ask Before Executing (Recommended)",
    desc: "Show a one-tap confirmation card before running Gamescope or audio changes.",
  },
  {
    key: "cloud_llm",
    label: "Cloud LLM (Google Gemini API)",
    desc: "Required only if using Gemini API. Sends prompts to Google's Gemini API.",
  },
  {
    key: "mic_access",
    label: "Microphone Access (Local STT)",
    desc: "Enable Push-to-Talk via PipeWire + local whisper.cpp.",
  },
  {
    key: "tts_output",
    label: "Local Voice Output (Piper TTS)",
    desc: "Speak gAIben's replies locally using Piper TTS.",
  },
  {
    key: "gamescope_control",
    label: "Gamescope Control",
    desc: "Allow FPS cap, FSR, and HDR changes via gamescope-dbus.",
  },
  {
    key: "audio_control",
    label: "Audio & Ducking Control",
    desc: "Allow wpctl volume adjustments and automatic game audio ducking.",
  },
  {
    key: "system_telemetry",
    label: "System & Game Telemetry",
    desc: "Read active Steam AppID, temps, and battery for proactive suggestions.",
  },
];

export const SetupWizard: FC<SetupWizardProps> = ({ onComplete }) => {
  const [step, setStep] = useState<number>(1);
  const [finishing, setFinishing] = useState<boolean>(false);
  const [apiKeyDraft, setApiKeyDraft] = useState<string>("");

  const {
    hwInfo,
    llmStatus,
    setupStatus,
    busy,
    testingGemini,
    geminiTestResult,
    handleModeChange,
    handleProviderChange,
    handleGeminiModelChange,
    handleSaveGeminiApiKey,
    handleTestGemini,
    handleDownloadRecommended,
    handleDownloadVoiceOnly,
    handleCancelDownload,
  } = useModelSetup();
  const { perms, busyKey, togglePermission } = usePermissions();

  const dl = setupStatus?.download_progress;
  const activeProvider = llmStatus?.provider || "ollama";
  const geminiOptions =
    llmStatus?.gemini_models?.length
      ? llmStatus.gemini_models.map((m) => ({ data: m.id, label: m.label }))
      : DEFAULT_GEMINI_MODELS;

  const handleFinish = async () => {
    setFinishing(true);
    try {
      await completeSetup();
      onComplete();
    } finally {
      setFinishing(false);
    }
  };

  return (
    <div>
      <PanelSection title={`Welcome to gAIben — Setup (${step}/4)`}>
        {step === 1 && (
          <>
            <PanelSectionRow>
              <div
                style={{
                  fontSize: "12px",
                  padding: "var(--gaiben-space-md)",
                  borderRadius: "var(--gaiben-radius-md)",
                  background: "var(--gaiben-bg-surface)",
                  width: "100%",
                }}
              >
                <div style={{ fontWeight: 700, marginBottom: "4px" }}>
                  Choose Local Ollama or Cloud Gemini
                </div>
                <div style={{ opacity: 0.85 }}>
                  gAIben defaults to 100% local Ollama on <code>127.0.0.1:11434</code>, or you can
                  opt into Google Gemini API for zero local VRAM/CPU usage.
                </div>
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <DropdownItem
                label="LLM Provider"
                rgOptions={PROVIDER_OPTIONS}
                selectedOption={activeProvider}
                disabled={busy}
                onChange={(opt) => handleProviderChange(opt.data as "ollama" | "gemini")}
              />
            </PanelSectionRow>

            {hwInfo && (
              <PanelSectionRow>
                <div
                  style={{
                    fontSize: "11px",
                    padding: "var(--gaiben-space-md)",
                    borderRadius: "var(--gaiben-radius-md)",
                    background: "var(--gaiben-bg-surface-subtle)",
                    width: "100%",
                  }}
                >
                  <div>
                    Detected: <strong>{hwInfo.hardware.device_name}</strong>
                  </div>
                  <div>
                    RAM: {hwInfo.hardware.ram_gb} GB •{" "}
                    {hwInfo.hardware.is_dedicated_vram
                      ? `Dedicated VRAM: ${hwInfo.hardware.vram_gb} GB`
                      : "Unified APU"}{" "}
                    • {hwInfo.hardware.cpu_threads} threads
                  </div>
                  <div style={{ color: "var(--gaiben-success)", marginTop: "3px" }}>
                    Recommended Mode: {hwInfo.active_profile.label} ({hwInfo.active_profile.subtitle})
                  </div>
                </div>
              </PanelSectionRow>
            )}

            {activeProvider === "ollama" && (
              <PanelSectionRow>
                <DropdownItem
                  label="Performance Mode"
                  rgOptions={MODE_OPTIONS}
                  selectedOption={hwInfo?.mode_override || "auto"}
                  disabled={busy}
                  onChange={(opt) => handleModeChange(String(opt.data))}
                />
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(2)}>
                {activeProvider === "gemini"
                  ? "Next: Configure Gemini API"
                  : "Next: Local Runtime & Model"}
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        {step === 2 && activeProvider === "gemini" && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "11px", opacity: 0.9, width: "100%" }}>
                No local Ollama or GGUF model download required! Enter your Gemini API key below
                (and enable <code>Cloud LLM</code> in Step 3).
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <DropdownItem
                label="Gemini Model"
                rgOptions={geminiOptions}
                selectedOption={llmStatus?.gemini_model || "gemini-4-hydrogen"}
                onChange={(opt) => handleGeminiModelChange(String(opt.data))}
              />
            </PanelSectionRow>

            <PanelSectionRow>
              <TextField
                label="Gemini API Key"
                bIsPassword={true}
                value={apiKeyDraft}
                onChange={(e) => setApiKeyDraft(e.target.value)}
                description={
                  llmStatus?.gemini_api_key_set
                    ? `Current key: ${llmStatus.gemini_api_key_masked}`
                    : "Or add gemini_api_key in ~/homebrew/settings/gAIben/settings.json"
                }
              />
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem
                layout="below"
                disabled={!apiKeyDraft.trim()}
                onClick={() => {
                  handleSaveGeminiApiKey(apiKeyDraft);
                  setApiKeyDraft("");
                }}
              >
                Save Gemini API Key
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={handleTestGemini} disabled={testingGemini}>
                {testingGemini ? "Testing..." : "Test Gemini Connection"}
              </ButtonItem>
            </PanelSectionRow>

            {geminiTestResult && (
              <PanelSectionRow>
                <div
                  style={{
                    fontSize: "11px",
                    color: geminiTestResult.ok ? "var(--gaiben-success)" : "var(--gaiben-danger)",
                  }}
                >
                  {geminiTestResult.message}
                </div>
              </PanelSectionRow>
            )}

            {setupStatus && !setupStatus.binaries.whisper_cli && (
              <PanelSectionRow>
                <div
                  style={{
                    fontSize: "10px",
                    opacity: 0.85,
                    width: "100%",
                    padding: "var(--gaiben-space-sm)",
                    borderRadius: "var(--gaiben-radius-md)",
                    background: "var(--gaiben-bg-surface-subtle)",
                  }}
                >
                  For Push-to-Talk STT on Arch/CachyOS, install:{" "}
                  <code>sudo pacman -S whisper-cpp ggml-vulkan</code>
                </div>
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              {dl?.running ? (
                <ButtonItem layout="below" onClick={handleCancelDownload}>
                  Cancel Voice Download
                </ButtonItem>
              ) : (
                <ButtonItem layout="below" onClick={handleDownloadVoiceOnly}>
                  Optional: Download Local Voice & STT (Piper + Whisper)
                </ButtonItem>
              )}
            </PanelSectionRow>

            {dl?.running && (
              <PanelSectionRow>
                <DownloadProgressBar progress={dl} />
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(3)}>
                Next: Choose Permissions
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(1)}>
                Back
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        {step === 2 && activeProvider === "ollama" && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "12px", opacity: 0.9, width: "100%" }}>
                Install local <code>ollama</code> (or reuse your system Ollama), <code>piper</code>,
                and pull <code>{hwInfo?.active_profile.recommended_model_id || "qwen3.5:9b"}</code>{" "}
                for <strong>{hwInfo?.active_profile.label || "your hardware"}</strong>.
              </div>
            </PanelSectionRow>

            {setupStatus && (
              <>
                <PanelSectionRow>
                  <div style={{ fontSize: "11px", opacity: 0.8, width: "100%" }}>
                    Binaries: ollama ({setupStatus.binaries.ollama ? setupStatus.ollama_source : "Missing"}) •
                    whisper-cli ({setupStatus.binaries.whisper_cli ? "OK" : "Missing"}) • piper (
                    {setupStatus.binaries.piper ? "OK" : "Missing"}) • voice (
                    {setupStatus.fallback_voice.detected || setupStatus.gaben_voice.detected
                      ? "OK"
                      : "Missing"}
                    )
                  </div>
                </PanelSectionRow>

                {(!setupStatus.binaries.ollama || !setupStatus.binaries.whisper_cli) && (
                  <PanelSectionRow>
                    <div
                      style={{
                        fontSize: "10px",
                        opacity: 0.85,
                        width: "100%",
                        padding: "var(--gaiben-space-sm)",
                        borderRadius: "var(--gaiben-radius-md)",
                        background: "var(--gaiben-bg-surface-subtle)",
                        lineHeight: "15px",
                      }}
                    >
                      <div style={{ fontWeight: 600, marginBottom: "2px" }}>
                        Arch / CachyOS System Packages:
                      </div>
                      {!setupStatus.binaries.ollama && (
                        <div>
                          Local LLM: <code>sudo pacman -S ollama-rocm</code> (AMD) /{" "}
                          <code>ollama-cuda</code> (NVIDIA) / <code>ollama</code> (CPU)
                        </div>
                      )}
                      {!setupStatus.binaries.whisper_cli && (
                        <div>
                          Voice STT: <code>sudo pacman -S whisper-cpp ggml-vulkan</code>
                        </div>
                      )}
                    </div>
                  </PanelSectionRow>
                )}
              </>
            )}

            {dl?.running && (
              <PanelSectionRow>
                <DownloadProgressBar progress={dl} />
              </PanelSectionRow>
            )}

            {dl?.error && !dl.running && (
              <PanelSectionRow>
                <div style={{ fontSize: "11px", color: "var(--gaiben-danger)", wordBreak: "break-word" }}>
                  Download failed: {dl.error}
                </div>
              </PanelSectionRow>
            )}

            {!dl?.error && !dl?.running && dl?.status_message && (
              <PanelSectionRow>
                <div style={{ fontSize: "11px", color: "var(--gaiben-success)", wordBreak: "break-word" }}>
                  {dl.status_message}
                </div>
              </PanelSectionRow>
            )}

            <PanelSectionRow>
              {dl?.running ? (
                <ButtonItem layout="below" onClick={handleCancelDownload}>
                  Cancel Download
                </ButtonItem>
              ) : (
                <ButtonItem layout="below" onClick={handleDownloadRecommended}>
                  Download Local Runtime & Model
                </ButtonItem>
              )}
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(3)}>
                Next: Choose Permissions
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(1)}>
                Back
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        {step === 3 && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "11px", opacity: 0.85, width: "100%" }}>
                Opt in only to the capabilities you want. Everything can be changed anytime in the
                Permissions tab.
              </div>
            </PanelSectionRow>

            {perms &&
              QUICK_PERMS.map((item) => (
                <PanelSectionRow key={item.key}>
                  <ToggleField
                    label={item.label}
                    description={item.desc}
                    checked={Boolean(perms[item.key])}
                    disabled={busyKey === item.key}
                    onChange={(val) => togglePermission(item.key, val)}
                  />
                </PanelSectionRow>
              ))}

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(4)}>
                Next: Finish
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(2)}>
                Back
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        {step === 4 && (
          <>
            <PanelSectionRow>
              <div
                style={{
                  fontSize: "12px",
                  padding: "var(--gaiben-space-md)",
                  borderRadius: "var(--gaiben-radius-md)",
                  background: "var(--gaiben-bg-surface)",
                  width: "100%",
                }}
              >
                <div style={{ fontWeight: 700, color: "var(--gaiben-success)" }}>
                  gAIben is Ready
                </div>
                <div style={{ marginTop: "4px", opacity: 0.85 }}>
                  Provider:{" "}
                  <strong>
                    {activeProvider === "gemini"
                      ? `Cloud Gemini (${llmStatus?.gemini_model || "gemini-4-hydrogen"})`
                      : "Local Ollama (127.0.0.1:11434)"}
                  </strong>
                  . You can re-run this walkthrough anytime from{" "}
                  <strong>Model Setup → Reset Settings</strong>.
                </div>
                {setupStatus && (
                  <div
                    style={{
                      fontSize: "11px",
                      opacity: 0.75,
                      marginTop: "6px",
                      wordBreak: "break-all",
                    }}
                  >
                    Optional custom GabeN voice folder: {setupStatus.gaben_voice.expected_dir}
                  </div>
                )}
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={handleFinish} disabled={finishing}>
                {finishing ? "Finishing..." : "Finish Setup & Open gAIben"}
              </ButtonItem>
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(3)}>
                Back
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
      </PanelSection>
    </div>
  );
};
