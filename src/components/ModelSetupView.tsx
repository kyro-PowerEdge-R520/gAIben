import { FC } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
  ToggleField,
} from "@decky/ui";
import { useModelSetup } from "../hooks/useModelSetup";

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
    updating,
    confirmUpdate,
    updateResult,
    confirmReset,
    resetting,
    handleModeChange,
    handleModelChange,
    handlePersonaToggle,
    handleStartStop,
    handleDownloadRecommended,
    handleCancelDownload,
    handleBetaUpdate,
    cancelBetaUpdateConfirm,
    handleResetAllSettings,
    cancelResetConfirm,
  } = useModelSetup();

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
          <ToggleField
            label="gAIben Persona"
            description="Concise, calm, dry deadpan wit so replies stay short over gameplay."
            checked={Boolean(llmStatus?.gaben_persona ?? true)}
            onChange={handlePersonaToggle}
          />
        </PanelSectionRow>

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

      <PanelSection title="Piper Voice & First-Run Setup">
        {setupStatus && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "11px", width: "100%", opacity: 0.9 }}>
                <div>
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
                whisper-cli ({setupStatus.binaries.whisper_cli ? "OK" : "Optional"}) • piper (
                {setupStatus.binaries.piper ? "OK" : "Missing"})
              </div>
            </PanelSectionRow>

            {!setupStatus.binaries.ollama && (
              <PanelSectionRow>
                <div style={{ fontSize: "10px", opacity: 0.75, width: "100%" }}>
                  Tip: On Arch/CachyOS you can also install system GPU Ollama with{" "}
                  <code>sudo pacman -S ollama-rocm</code> (AMD) or <code>ollama-cuda</code> (NVIDIA).
                </div>
              </PanelSectionRow>
            )}
          </>
        )}

        {dl?.running && (
          <PanelSectionRow>
            <ProgressBarWithInfo
              nProgress={dl.percent}
              sOperationText={`Downloading ${dl.current_item}`}
              sTimeRemaining={`${Math.round(dl.bytes_downloaded / (1024 * 1024))} MB`}
            />
          </PanelSectionRow>
        )}

        {dl?.error && !dl.running && (
          <PanelSectionRow>
            <div style={{ fontSize: "11px", color: "var(--gaiben-danger)" }}>
              Download error: {dl.error}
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
              Download Local Runtime & Recommended Model
            </ButtonItem>
          )}
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Beta Updates & Build Info">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={updating}
            description={
              confirmUpdate
                ? "Click again to confirm pulling latest commits from Git, rebuilding, and restarting Decky."
                : "Manual only — gAIben never checks for updates in the background."
            }
            onClick={handleBetaUpdate}
          >
            {updating
              ? "Updating from Git..."
              : confirmUpdate
              ? "Confirm Update from Git (Beta)"
              : "Update from Git (Beta)"}
          </ButtonItem>
        </PanelSectionRow>

        {confirmUpdate && !updating && (
          <PanelSectionRow>
            <ButtonItem layout="below" onClick={cancelBetaUpdateConfirm}>
              Cancel Update
            </ButtonItem>
          </PanelSectionRow>
        )}

        {updateResult && (
          <PanelSectionRow>
            <div
              style={{
                fontSize: "11px",
                padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-surface-subtle)",
                color: updateResult.ok ? "var(--gaiben-success)" : "var(--gaiben-danger)",
                width: "100%",
                wordBreak: "break-word",
              }}
            >
              {updateResult.ok
                ? `Updated cleanly to commit ${updateResult.commit || "latest"}.`
                : `Update error: ${updateResult.error || "Unknown error"}`}
            </div>
          </PanelSectionRow>
        )}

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
    </div>
  );
};
