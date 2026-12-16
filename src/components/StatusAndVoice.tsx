import { FC, useState } from "react";
import {
  ButtonItem,
  PanelSection,
  PanelSectionRow,
  SliderField,
  TextField,
  ToggleField,
} from "@decky/ui";
import { useGaibenStatus } from "../hooks/useGaibenStatus";

const WAKE_WORD_LIST = [
  "Hey Steam",
  "Steam",
  "Computer",
  "Hey GabeN",
  "Hey Gabe",
  "Gabe",
];

export const StatusAndVoice: FC = () => {
  const {
    hwInfo,
    llm,
    voice,
    perms,
    pending,
    pttBusy,
    ttsBusy,
    promptBusy,
    handlePTT,
    handleSendTextPrompt,
    handleTestVoice,
    handleTtsVolumeChange,
    handleWakeWordToggle,
    handleApprove,
    handleReject,
  } = useGaibenStatus();

  const [promptDraft, setPromptDraft] = useState<string>("");

  const onSubmitPrompt = async () => {
    const ok = await handleSendTextPrompt(promptDraft);
    if (ok) {
      setPromptDraft("");
    }
  };

  return (
    <div>
      <PanelSection title="gAIben Status">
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
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700 }}>
              <span>{hwInfo ? hwInfo.hardware.device_name : "Detecting hardware..."}</span>
              <span
                style={{
                  color:
                    llm?.provider === "gemini"
                      ? llm.cloud_llm_permitted && llm.gemini_api_key_set
                        ? "var(--gaiben-success)"
                        : "var(--gaiben-warning)"
                      : llm?.running
                      ? "var(--gaiben-success)"
                      : "var(--gaiben-warning)",
                }}
              >
                {llm?.provider === "gemini"
                  ? llm.cloud_llm_permitted && llm.gemini_api_key_set
                    ? "Gemini Ready"
                    : "Gemini Setup Needed"
                  : llm?.running
                  ? llm.healthy
                    ? "LLM Ready"
                    : "Starting"
                  : "LLM Stopped"}
              </span>
            </div>
            {hwInfo && (
              <div style={{ fontSize: "11px", opacity: 0.85, marginTop: "3px" }}>
                Mode: <strong>{hwInfo.active_profile.label}</strong> • RAM:{" "}
                {hwInfo.hardware.ram_gb} GB •{" "}
                {hwInfo.hardware.is_dedicated_vram
                  ? `VRAM: ${hwInfo.hardware.vram_gb} GB`
                  : "Unified APU"}
              </div>
            )}
            <div style={{ fontSize: "10px", opacity: 0.7, marginTop: "2px" }}>
              {llm?.provider === "gemini" ? (
                <>
                  Cloud: Gemini ({llm.gemini_model}) • PTT Chord: {voice?.ptt_chord || "Steam + L4"}
                </>
              ) : (
                <>
                  Ollama: 127.0.0.1:11434 (
                  {llm?.ollama_source === "system"
                    ? "System"
                    : llm?.ollama_source === "plugin_local"
                    ? "Plugin-Local"
                    : "Not installed"}
                  ) • PTT Chord: {voice?.ptt_chord || "Steam + L4"}
                </>
              )}
            </div>
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem layout="below" onClick={handlePTT} disabled={pttBusy}>
            {pttBusy ? "Listening (Local Mic)..." : "Push-to-Talk (Speak Command)"}
          </ButtonItem>
        </PanelSectionRow>

        <PanelSectionRow>
          <TextField
            label="Quick Text Command"
            value={promptDraft}
            onChange={(e) => setPromptDraft(e.target.value)}
            description="Test chat, gAIben persona, or tool calling without a mic."
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={onSubmitPrompt}
            disabled={promptBusy || !promptDraft.trim()}
          >
            {promptBusy ? "Thinking..." : "Send to gAIben"}
          </ButtonItem>
        </PanelSectionRow>

        <PanelSectionRow>
          <SliderField
            label="gAIben Voice Volume"
            value={voice?.tts?.volume_percent ?? 100}
            min={0}
            max={150}
            step={5}
            showValue={true}
            valueSuffix="%"
            onChange={handleTtsVolumeChange}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem layout="below" onClick={handleTestVoice} disabled={ttsBusy}>
            {ttsBusy ? "Speaking..." : "Test gAIben Voice (Piper TTS)"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {pending.length > 0 && (
        <PanelSection title={`Pending Confirmations (${pending.length})`}>
          {pending.map((card) => (
            <div
              key={card.id}
              style={{
                padding: "var(--gaiben-space-md)",
                marginBottom: "var(--gaiben-space-sm)",
                borderRadius: "var(--gaiben-radius-md)",
                background: "var(--gaiben-bg-warning)",
                border: "1px solid var(--gaiben-border-warning)",
              }}
            >
              <div style={{ fontSize: "12px", fontWeight: 600 }}>{card.summary}</div>
              <PanelSectionRow>
                <ButtonItem layout="below" onClick={() => handleApprove(card.id)}>
                  Approve & Execute
                </ButtonItem>
              </PanelSectionRow>
              <PanelSectionRow>
                <ButtonItem layout="below" onClick={() => handleReject(card.id)}>
                  Reject
                </ButtonItem>
              </PanelSectionRow>
            </div>
          ))}
        </PanelSection>
      )}

      <PanelSection title="Live Transcript">
        <PanelSectionRow>
          <div
            style={{
              fontSize: "11px",
              padding: "var(--gaiben-space-md)",
              borderRadius: "var(--gaiben-radius-md)",
              background: "var(--gaiben-bg-surface-subtle)",
              width: "100%",
              minHeight: "48px",
            }}
          >
            {voice?.last_wake_word && (
              <div style={{ fontSize: "10px", color: "var(--gaiben-success)", marginBottom: "2px" }}>
                Last Wake Word: {voice.last_wake_word}
              </div>
            )}
            <div>
              <strong>You:</strong>{" "}
              {voice?.last_transcript || "No voice command recorded yet."}
            </div>
            {voice?.last_reply && (
              <div style={{ marginTop: "4px", opacity: 0.9 }}>
                <strong>gAIben:</strong> {voice.last_reply}
              </div>
            )}
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Local Wake Words">
        {!perms?.wake_word_listening && (
          <PanelSectionRow>
            <div style={{ fontSize: "11px", opacity: 0.75 }}>
              Passive wake-word listening is currently OFF. Enable both{" "}
              <strong>Microphone Access</strong> and <strong>Local Wake-Word Listening</strong> in
              Permissions to activate.
            </div>
          </PanelSectionRow>
        )}

        {WAKE_WORD_LIST.map((word) => (
          <PanelSectionRow key={word}>
            <ToggleField
              label={word}
              checked={Boolean(voice?.wake_words?.[word])}
              onChange={(val) => handleWakeWordToggle(word, val)}
            />
          </PanelSectionRow>
        ))}
      </PanelSection>
    </div>
  );
};
