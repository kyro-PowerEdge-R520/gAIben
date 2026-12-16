import { FC, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ProgressBarWithInfo,
  ToggleField,
} from "@decky/ui";
import { completeSetup, PermissionKey } from "../api";
import { useModelSetup } from "../hooks/useModelSetup";
import { usePermissions } from "../hooks/usePermissions";

interface SetupWizardProps {
  onComplete: () => void;
}

const MODE_OPTIONS = [
  { data: "auto", label: "Auto (Recommended)" },
  { data: "feather", label: "Feather — 16 GB Handheld" },
  { data: "portable", label: "Portable — 24-32 GB Handheld" },
  { data: "balanced", label: "Balanced — 8-12 GB VRAM" },
  { data: "overdrive", label: "Overdrive — 16 GB+ VRAM" },
];

const QUICK_PERMS: { key: PermissionKey; label: string; desc: string }[] = [
  {
    key: "require_confirmation",
    label: "Ask Before Executing (Recommended)",
    desc: "Show a one-tap confirmation card before running Gamescope or audio changes.",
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

  const {
    hwInfo,
    setupStatus,
    busy,
    handleModeChange,
    handleDownloadRecommended,
    handleCancelDownload,
  } = useModelSetup();
  const { perms, busyKey, togglePermission } = usePermissions();

  const dl = setupStatus?.download_progress;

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
                  100% Local & Air-Gapped by Default
                </div>
                <div style={{ opacity: 0.85 }}>
                  gAIben runs inference locally via Ollama on <code>127.0.0.1:11434</code>. Every
                  permission starts OFF until you opt in.
                </div>
              </div>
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

            <PanelSectionRow>
              <DropdownItem
                label="Performance Mode"
                rgOptions={MODE_OPTIONS}
                selectedOption={hwInfo?.mode_override || "auto"}
                disabled={busy}
                onChange={(opt) => handleModeChange(String(opt.data))}
              />
            </PanelSectionRow>

            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => setStep(2)}>
                Next: Local Runtime & Model
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        {step === 2 && (
          <>
            <PanelSectionRow>
              <div style={{ fontSize: "12px", opacity: 0.9, width: "100%" }}>
                Install local <code>ollama</code> (or reuse your system Ollama), <code>piper</code>,
                and pull <code>{hwInfo?.active_profile.recommended_model_id || "qwen2.5:7b"}</code>{" "}
                for <strong>{hwInfo?.active_profile.label || "your hardware"}</strong>.
              </div>
            </PanelSectionRow>

            {setupStatus && (
              <PanelSectionRow>
                <div style={{ fontSize: "11px", opacity: 0.8, width: "100%" }}>
                  Binaries: ollama ({setupStatus.binaries.ollama ? setupStatus.ollama_source : "Missing"}) •
                  whisper-cli ({setupStatus.binaries.whisper_cli ? "OK" : "Optional"}) • piper (
                  {setupStatus.binaries.piper ? "OK" : "Missing"})
                </div>
              </PanelSectionRow>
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
                  You can re-run this walkthrough anytime from <strong>Model Setup → Reset Settings</strong>.
                </div>
                {setupStatus && (
                  <div style={{ fontSize: "11px", opacity: 0.75, marginTop: "6px", wordBreak: "break-all" }}>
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
