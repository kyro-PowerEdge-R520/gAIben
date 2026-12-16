import { FC, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  TextField,
  ToggleField,
} from "@decky/ui";
import { useModelSetup } from "../hooks/useModelSetup";
import { DownloadProgressBar } from "./DownloadProgressBar";

const PROVIDER_OPTIONS = [
  { data: "ollama", label: "Local (Ollama — 127.0.0.1:11434)" },
  { data: "gemini", label: "Cloud (Google Gemini API)" },
];

const DEFAULT_GEMINI_MODELS = [
  { data: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash-Lite (Fastest / Low-Cost)" },
  { data: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen (Balanced Default)" },
  { data: "gemini-4-neon", label: "Gemini 4 Neon (Deep Reasoning)" },
];

const MODE_OPTIONS = [
  { data: "auto", label: "Auto (Detect Hardware)" },
  { data: "feather", label: "Feather (Ultra Lightweight — 16 GB Handheld)" },
  { data: "portable", label: "Portable (Lightweight — 24-32 GB Handheld)" },
  { data: "balanced", label: "Balanced (Medium — 8-12 GB VRAM)" },
  { data: "overdrive", label: "Overdrive (Advanced — 16 GB+ VRAM)" },
];

interface ModelSetupViewProps {
  onResetToWizard?: () => void;
}

export const ModelSetupView: FC<ModelSetupViewProps> = ({ onResetToWizard }) => {
  const {
    hwInfo,
    llmStatus,
    setupStatus,
    buildInfo,
    busy,
    confirmReset,
    resetting,
    testingGemini,
    geminiTestResult,
    recentLogs,
    loadingLogs,
    handleModeChange,
    handleModelChange,
    handlePersonaToggle,
    handleProviderChange,
    handleGeminiModelChange,
    handleSaveGeminiApiKey,
    handleTestGemini,
    handleStartStop,
    handleDownloadRecommended,
    handleDownloadVoiceOnly,
    handleCancelDownload,
    handleResetAllSettings,
    cancelResetConfirm,
    handleLoadRecentLogs,
  } = useModelSetup();

  const [apiKeyDraft, setApiKeyDraft] = useState<string>("");
  const activeProvider = llmStatus?.provider || "ollama";
  const geminiOptions =
    llmStatus?.gemini_models?.length
      ? llmStatus.gemini_models.map((m) => ({ data: m.id, label: m.label }))
      : DEFAULT_GEMINI_MODELS;

  const modelOptions = (setupStatus?.models || []).map((m) => ({
    data: m.id,
    label: `${m.installed ? "[Installed] " : ""}${m.name} (${m.size_mb} MB)`,
  }));

  const selectedModel =
    llmStatus?.selected_model_id || hwInfo?.active_profile.recommended_model_id || "";

  const dl = setupStatus?.download_progress;

  return (
    <div>
      <PanelSection title="Hardware Profile">
        {hwInfo && (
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
              <div style={{ fontWeight: 700 }}>{hwInfo.hardware.device_name}</div>
              <div style={{ opacity: 0.85, marginTop: "2px" }}>
                RAM: {hwInfo.hardware.ram_gb} GB •{" "}
                {hwInfo.hardware.is_dedicated_vram
                  ? `Dedicated VRAM: ${hwInfo.hardware.vram_gb} GB`
                  : "Unified APU Memory"}{" "}
                • {hwInfo.hardware.cpu_threads} threads
              </div>
              <div style={{ marginTop: "4px", fontSize: "11px", color: "var(--gaiben-success)" }}>
                Active: {hwInfo.active_profile.label} ({hwInfo.active_profile.subtitle})
              </div>
              <div style={{ fontSize: "11px", opacity: 0.75 }}>
                Context: <code>{hwInfo.active_profile.num_ctx}</code> • Keep-alive:{" "}
                {hwInfo.active_profile.ollama_keep_alive === "-1"
                  ? "Resident"
                  : hwInfo.active_profile.ollama_keep_alive}
              </div>
            </div>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <DropdownItem
            label="Performance Mode"
            rgOptions={MODE_OPTIONS}
            selectedOption={hwInfo?.mode_override || "auto"}
            disabled={busy}
            onChange={(opt) => handleModeChange(String(opt.data))}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="LLM Provider">
        <PanelSectionRow>
          <DropdownItem
            label="Inference Provider"
            rgOptions={PROVIDER_OPTIONS}
            selectedOption={activeProvider}
            disabled={busy}
            onChange={(opt) => handleProviderChange(opt.data as "ollama" | "gemini")}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ToggleField
            label="gAIben Persona"
            description="Concise, calm, dry deadpan wit so replies stay short over gameplay."
            checked={Boolean(llmStatus?.gaben_persona ?? true)}
            onChange={handlePersonaToggle}
          />
        </PanelSectionRow>
      </PanelSection>

      {activeProvider === "gemini" ? (
        <PanelSection title="Cloud LLM (Google Gemini API)">
          <PanelSectionRow>
            <div style={{ fontSize: "11px", opacity: 0.85, width: "100%" }}>
              <div>
                Permission <code>cloud_llm</code>:{" "}
                <strong
                  style={{
                    color: llmStatus?.cloud_llm_permitted
                      ? "var(--gaiben-success)"
                      : "var(--gaiben-warning)",
                  }}
                >
                  {llmStatus?.cloud_llm_permitted ? "ENABLED" : "OFF (Enable in Permissions)"}
                </strong>
              </div>
              <div style={{ marginTop: "2px" }}>
                API Key:{" "}
                <strong>
                  {llmStatus?.gemini_api_key_set
                    ? `Configured (${llmStatus.gemini_api_key_masked})`
                    : "Not set"}
                </strong>
              </div>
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
              description={`Paste key here or set "gemini_api_key" in ${
                llmStatus?.settings_path || "~/homebrew/settings/gAIben/settings.json"
              }`}
            />
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => {
                handleSaveGeminiApiKey(apiKeyDraft);
                setApiKeyDraft("");
              }}
              disabled={!apiKeyDraft.trim()}
            >
              Save Gemini API Key
            </ButtonItem>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem layout="below" onClick={handleTestGemini} disabled={testingGemini}>
              {testingGemini ? "Testing Gemini API..." : "Test Gemini Connection"}
            </ButtonItem>
          </PanelSectionRow>

          {geminiTestResult && (
            <PanelSectionRow>
              <div
                style={{
                  fontSize: "11px",
                  color: geminiTestResult.ok ? "var(--gaiben-success)" : "var(--gaiben-danger)",
                  width: "100%",
                  wordBreak: "break-word",
                }}
              >
                {geminiTestResult.message}
              </div>
            </PanelSectionRow>
          )}
        </PanelSection>
      ) : (
        <PanelSection title="Local Ollama LLM (127.0.0.1:11434)">
          <PanelSectionRow>
            <div style={{ fontSize: "12px", width: "100%" }}>
              <div>
                Status:{" "}
                <strong
                  style={{
                    color: llmStatus?.running ? "var(--gaiben-success)" : "var(--gaiben-warning)",
                  }}
                >
                  {llmStatus?.running
                    ? llmStatus.healthy
                      ? "Running & Healthy"
                      : "Starting..."
                    : "Stopped"}
                </strong>
                {llmStatus?.model_name ? ` • ${llmStatus.model_name}` : ""}
              </div>
              <div style={{ fontSize: "11px", opacity: 0.8, marginTop: "2px" }}>
                Backend:{" "}
                <strong>
                  {llmStatus?.ollama_source === "system"
                    ? "System Ollama (PATH)"
                    : llmStatus?.ollama_source === "plugin_local"
                    ? "Plugin-Local Ollama"
                    : "Not installed"}
                </strong>
              </div>
            </div>
          </PanelSectionRow>

          {modelOptions.length > 0 && (
            <PanelSectionRow>
              <DropdownItem
                label="Local Model"
                rgOptions={modelOptions}
                selectedOption={selectedModel}
                onChange={(opt) => handleModelChange(String(opt.data))}
              />
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <ButtonItem layout="below" onClick={handleStartStop} disabled={busy}>
              {llmStatus?.running && llmStatus.managed_by_gaiben
                ? "Stop Plugin Ollama"
                : llmStatus?.running
                ? "Reconnect Local Ollama"
                : "Start Local Ollama"}
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      )}

      <PanelSection title="Piper Voice & First-Run Setup">
        {setupStatus && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "11px", width: "100%", opacity: 0.9 }}>
                <div>
                  Fallback Piper Voice:{" "}
                  <strong
                    style={{
                      color: setupStatus.fallback_voice.detected
                        ? "var(--gaiben-success)"
                        : "var(--gaiben-warning)",
                    }}
                  >
                    {setupStatus.fallback_voice.detected ? "OK (en_US-ryan-medium)" : "Missing"}
                  </strong>
                </div>
                <div style={{ marginTop: "2px" }}>
                  Custom GabeN Voice:{" "}
                  <strong
                    style={{
                      color: setupStatus.gaben_voice.detected
                        ? "var(--gaiben-success)"
                        : "var(--gaiben-warning)",
                    }}
                  >
                    {setupStatus.gaben_voice.detected
                      ? "Detected (.onnx)"
                      : "Not installed (using local fallback)"}
                  </strong>
                </div>
                <div style={{ opacity: 0.75, marginTop: "2px", wordBreak: "break-all" }}>
                  Drop `.onnx` + `.onnx.json` into: {setupStatus.gaben_voice.expected_dir}
                </div>
              </div>
            </PanelSectionRow>

            <PanelSectionRow>
              <div style={{ fontSize: "11px", width: "100%", opacity: 0.85 }}>
                Binaries: ollama ({setupStatus.binaries.ollama ? setupStatus.ollama_source : "Missing"}) •
                whisper-cli ({setupStatus.binaries.whisper_cli ? "OK" : "Missing"}) • piper (
                {setupStatus.binaries.piper ? "OK" : "Missing"})
              </div>
            </PanelSectionRow>

            {(!setupStatus.binaries.whisper_cli ||
              (activeProvider === "ollama" && !setupStatus.binaries.ollama)) && (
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
                  {activeProvider === "ollama" && !setupStatus.binaries.ollama && (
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
            <div
              style={{
                fontSize: "11px",
                padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-surface-subtle)",
                color: "var(--gaiben-danger)",
                width: "100%",
                wordBreak: "break-word",
              }}
            >
              Download failed: {dl.error}
            </div>
          </PanelSectionRow>
        )}

        {!dl?.error && !dl?.running && dl?.status_message && (
          <PanelSectionRow>
            <div
              style={{
                fontSize: "11px",
                padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-surface-subtle)",
                color: "var(--gaiben-success)",
                width: "100%",
                wordBreak: "break-word",
              }}
            >
              {dl.status_message}
            </div>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          {dl?.running ? (
            <ButtonItem layout="below" onClick={handleCancelDownload}>
              Cancel Download
            </ButtonItem>
          ) : activeProvider === "gemini" ? (
            <ButtonItem layout="below" onClick={handleDownloadVoiceOnly}>
              Download Local Voice & STT Only (Piper + Whisper)
            </ButtonItem>
          ) : (
            <ButtonItem layout="below" onClick={handleDownloadRecommended}>
              Download Local Runtime & Selected Model
            </ButtonItem>
          )}
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Reset & Build Info">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={resetting}
            description={
              confirmReset
                ? "Click again to reset all settings & permissions to deny-by-default and re-run the walkthrough."
                : "Resets settings.json and permissions.json to defaults and opens the setup walkthrough."
            }
            onClick={() => handleResetAllSettings(onResetToWizard)}
          >
            {resetting
              ? "Resetting..."
              : confirmReset
              ? "Confirm Reset & Re-run Walkthrough"
              : "Reset Settings & Re-run Walkthrough"}
          </ButtonItem>
        </PanelSectionRow>

        {confirmReset && !resetting && (
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={cancelResetConfirm}>
              Cancel Reset
            </ButtonItem>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <div style={{ fontSize: "11px", opacity: 0.7, width: "100%" }}>
            Installed build: <strong>v{buildInfo?.version || "0.1.0"}</strong> (commit{" "}
            <code>{buildInfo?.commit || "unknown"}</code>)
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Diagnostic Logs (logs.log)">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={loadingLogs}
            onClick={() => handleLoadRecentLogs(80)}
          >
            {loadingLogs ? "Loading logs.log..." : "View / Refresh logs.log"}
          </ButtonItem>
        </PanelSectionRow>

        {recentLogs && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "10px", opacity: 0.75, width: "100%", wordBreak: "break-all" }}>
                Path: <code>{recentLogs.path}</code>
              </div>
            </PanelSectionRow>
            <PanelSectionRow>
              <pre
                style={{
                  width: "100%",
                  maxHeight: "220px",
                  overflowY: "auto",
                  overflowX: "auto",
                  margin: 0,
                  padding: "var(--gaiben-space-sm)",
                  borderRadius: "var(--gaiben-radius-md)",
                  background: "var(--gaiben-bg-surface-subtle)",
                  fontSize: "9px",
                  lineHeight: "13px",
                  whiteSpace: "pre-wrap",
                  wordBreak: "break-all",
                }}
              >
                {recentLogs.lines.length > 0
                  ? recentLogs.lines.join("\n")
                  : "No log lines written yet."}
              </pre>
            </PanelSectionRow>
          </>
        )}
      </PanelSection>
    </div>
  );
};
