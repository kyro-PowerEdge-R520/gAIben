import { FC } from "react";
import { PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { PermissionKey } from "../api";
import { usePermissions } from "../hooks/usePermissions";

interface PermissionMeta {
  key: PermissionKey;
  label: string;
  description: string;
  warning?: string;
}

const PERMISSION_ITEMS: PermissionMeta[] = [
  {
    key: "require_confirmation",
    label: "Ask Before Executing Actions",
    description:
      "Recommended. Queues Gamescope, audio, and tool actions as one-tap confirmation cards before running.",
  },
  {
    key: "mic_access",
    label: "Microphone Access (Local STT)",
    description:
      "Allows PipeWire microphone capture and local whisper.cpp transcription. Audio never leaves this device.",
  },
  {
    key: "wake_word_listening",
    label: "Local Wake-Word Listening",
    description:
      "Passive local listening for enabled wake words (Hey Steam, Hey GabeN, etc.). Requires Microphone Access.",
  },
  {
    key: "tts_output",
    label: "Local Voice Output (Piper TTS)",
    description:
      "Allows local Piper TTS synthesis and PipeWire audio playback for gAIben's spoken replies.",
  },
  {
    key: "screen_vision",
    label: "On-Demand Screen Vision",
    description:
      "Allows grabbing a single frame from the gamescope PipeWire video node when you ask a visual question.",
  },
  {
    key: "gamescope_control",
    label: "Gamescope Control",
    description:
      "Allows runtime gamescope-dbus calls for FPS cap, FSR toggle/sharpness, and HDR.",
  },
  {
    key: "audio_control",
    label: "Audio & Ducking Control",
    description:
      "Allows wpctl volume adjustments and automatic game-audio ducking while listening or speaking.",
  },
  {
    key: "system_telemetry",
    label: "System & Game Telemetry",
    description:
      "Allows reading active Steam AppID, CPU/GPU temperatures, and battery/power draw for proactive suggestions.",
  },
  {
    key: "cloud_llm",
    label: "Cloud LLM (Google Gemini API)",
    description:
      "Allows using Google Gemini API instead of local Ollama (uses zero local VRAM/CPU).",
    warning:
      "PRIVACY WARNING: Enabling this sends your prompts (and captured game frames if Screen Vision is also ON) to Google's Gemini API. Keep OFF for 100% air-gapped local inference.",
  },
  {
    key: "internet_research",
    label: "Internet Research (Outbound Network)",
    description:
      "Allows outbound HTTP requests for deeper game walkthrough or wiki research.",
    warning:
      "PRIVACY WARNING: Enabling this allows search queries to leave your device over the network. All other features stay 100% local.",
  },
];

export const PermissionsChecklist: FC = () => {
  const { perms, busyKey, togglePermission } = usePermissions();

  if (!perms) {
    return (
      <PanelSection title="Permissions (Deny-by-Default)">
        <PanelSectionRow>
          <div style={{ fontSize: "12px", opacity: 0.8 }}>Loading permissions...</div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  return (
    <PanelSection title="Permissions (Backend-Enforced)">
      <PanelSectionRow>
        <div
          style={{
            fontSize: "12px",
            opacity: 0.85,
            padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
            borderRadius: "var(--gaiben-radius-md)",
            background: "var(--gaiben-bg-surface)",
          }}
        >
          Every capability defaults to OFF and is enforced in Python before any command, audio
          capture, or network call executes.
        </div>
      </PanelSectionRow>

      {PERMISSION_ITEMS.map((item) => {
        const disabled =
          busyKey === item.key ||
          (item.key === "wake_word_listening" && !perms.mic_access);

        return (
          <div key={item.key}>
            <PanelSectionRow>
              <ToggleField
                label={item.label}
                description={item.description}
                checked={Boolean(perms[item.key])}
                disabled={disabled}
                onChange={(val) => togglePermission(item.key, val)}
              />
            </PanelSectionRow>
            {item.warning && (
              <PanelSectionRow>
                <div
                  style={{
                    fontSize: "11px",
                    color: "var(--gaiben-warning)",
                    background: "var(--gaiben-bg-warning-strong)",
                    border: "1px solid var(--gaiben-border-warning)",
                    borderRadius: "var(--gaiben-radius-md)",
                    padding: "var(--gaiben-space-sm) var(--gaiben-space-md)",
                    marginTop: "-4px",
                    marginBottom: "var(--gaiben-space-sm)",
                  }}
                >
                  {item.warning}
                </div>
              </PanelSectionRow>
            )}
          </div>
        );
      })}
    </PanelSection>
  );
};
