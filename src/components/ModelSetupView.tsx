import { FC, useEffect, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
  ToggleField,
} from "@decky/ui";
import { toaster } from "@decky/api";
import {
  cancelDownload,
  getHardwareInfo,
  getLLMStatus,
  getSetupStatus,
  HardwareResponse,
  LLMStatus,
  selectModel,
  setGabenPersona,
  setHardwareMode,
  SetupStatus,
  startDownload,
  startLLMServer,
  stopLLMServer,
} from "../api";

const MODE_OPTIONS = [
  { data: "auto", label: "Auto (Detect Hardware)" },
  { data: "feather", label: "Feather (Ultra Lightweight — 16 GB Handheld)" },
  { data: "portable", label: "Portable (Lightweight — 24-32 GB Handheld)" },
  { data: "balanced", label: "Balanced (Medium — 8-12 GB VRAM)" },
  { data: "overdrive", label: "Overdrive (Advanced — 16 GB+ VRAM)" },
];

export const ModelSetupView: FC = () => {
  const [hwInfo, setHwInfo] = useState<HardwareResponse | null>(null);
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [busy, setBusy] = useState<boolean>(false);

  const refreshAll = () => {
    getHardwareInfo()
      .then((hw) => setHwInfo(hw))
      .catch((err) => console.error("Failed to fetch hardware info:", err));
    getLLMStatus()
      .then((llm) => setLlmStatus(llm))
      .catch((err) => console.error("Failed to fetch LLM status:", err));
    getSetupStatus()
      .then((setup) => setSetupStatus(setup))
      .catch((err) => console.error("Failed to fetch setup status:", err));
  };

  useEffect(() => {
    refreshAll();
  }, []);

  // Poll setup progress only while an active user-initiated download is running
  useEffect(() => {
    if (!setupStatus?.download_progress.running) return;
    const timer = setInterval(async () => {
      try {
        const s = await getSetupStatus();
        setSetupStatus(s);
      } catch {
        // ignore transient poll error
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [setupStatus?.download_progress.running]);

  const handleModeChange = async (mode: string) => {
    setBusy(true);
    try {
      const res = await setHardwareMode(mode);
      if (!res.ok && res.error) {
        toaster.toast({ title: "gAIben", body: res.error });
      }
      await refreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleModelChange = async (modelId: string) => {
    await selectModel(modelId);
    await refreshAll();
  };

  const handlePersonaToggle = async (enabled: boolean) => {
    await setGabenPersona(enabled);
    await refreshAll();
  };

  const handleStartStop = async () => {
    setBusy(true);
    try {
      if (llmStatus?.running) {
        await stopLLMServer();
        toaster.toast({ title: "gAIben LLM", body: "llama-server stopped." });
      } else {
        const res = await startLLMServer();
        if (!res.ok) {
          toaster.toast({
            title: "gAIben LLM",
            body: res.error || "Could not start llama-server.",
          });
        } else {
          toaster.toast({
            title: "gAIben LLM",
            body: "llama-server started on 127.0.0.1:8080.",
          });
        }
      }
      await refreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadRecommended = async () => {
    if (!hwInfo) return;
    const items = [
      "bin-llama-server",
      "bin-whisper-cli",
      "bin-piper",
      "stt-whisper-tiny-en",
      "voice-fallback-onnx",
      "voice-fallback-json",
      hwInfo.active_profile.recommended_model_id,
    ];
    const res = await startDownload(items);
    if (!res.ok) {
      toaster.toast({ title: "gAIben Setup", body: res.error || "Download failed to start." });
    } else {
      toaster.toast({
        title: "gAIben Setup",
        body: `Downloading local runtime & ${hwInfo.active_profile.label} model...`,
      });
    }
    await refreshAll();
  };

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
                padding: "8px",
                borderRadius: "6px",
                background: "rgba(255, 255, 255, 0.06)",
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
              <div style={{ marginTop: "4px", fontSize: "11px", color: "#66bb6a" }}>
                Active: {hwInfo.active_profile.label} ({hwInfo.active_profile.subtitle})
              </div>
              <div style={{ fontSize: "11px", opacity: 0.75 }}>
                Flags: <code>{hwInfo.active_profile.llama_flags.join(" ")}</code> • Idle unload:{" "}
                {hwInfo.active_profile.idle_unload_seconds > 0
                  ? `${hwInfo.active_profile.idle_unload_seconds}s`
                  : "Resident"}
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

      <PanelSection title="Local LLM Sidecar (127.0.0.1:8080)">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", width: "100%" }}>
            Status:{" "}
            <strong style={{ color: llmStatus?.running ? "#66bb6a" : "#ffb74d" }}>
              {llmStatus?.running
                ? llmStatus.healthy
                  ? "Running & Healthy"
                  : "Starting..."
                : "Stopped"}
            </strong>
            {llmStatus?.model_name ? ` • ${llmStatus.model_name}` : ""}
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
            {llmStatus?.running ? "Stop llama-server" : "Start llama-server"}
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
                      color: setupStatus.gaben_voice.detected ? "#66bb6a" : "#ffb74d",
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
                Binaries: llama-server ({setupStatus.binaries.llama_server ? "OK" : "Missing"}) •
                whisper-cli ({setupStatus.binaries.whisper_cli ? "OK" : "Missing"}) • piper (
                {setupStatus.binaries.piper ? "OK" : "Missing"})
              </div>
            </PanelSectionRow>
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
            <div style={{ fontSize: "11px", color: "#ef5350" }}>Download error: {dl.error}</div>
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          {dl?.running ? (
            <ButtonItem layout="below" onClick={() => cancelDownload().then(refreshAll)}>
              Cancel Download
            </ButtonItem>
          ) : (
            <ButtonItem layout="below" onClick={handleDownloadRecommended}>
              Download Local Runtime & Recommended Model
            </ButtonItem>
          )}
        </PanelSectionRow>
      </PanelSection>
    </div>
  );
};
