import { FC, useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow, ToggleField } from "@decky/ui";
import { toaster } from "@decky/api";
import {
  approveAction,
  getHardwareInfo,
  getLLMStatus,
  getPendingActions,
  getPermissions,
  getVoiceStatus,
  HardwareResponse,
  LLMStatus,
  PendingAction,
  PermissionsMap,
  rejectAction,
  setWakeWord,
  testGabenVoice,
  triggerPushToTalk,
  VoiceStatus,
} from "../api";

const WAKE_WORD_LIST = [
  "Hey, Steam",
  "Steam",
  "Computer",
  "Hey, GabeN",
  "Hey Gabe",
  "Gabe",
];

export const StatusAndVoice: FC = () => {
  const [hwInfo, setHwInfo] = useState<HardwareResponse | null>(null);
  const [llm, setLlm] = useState<LLMStatus | null>(null);
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [perms, setPerms] = useState<PermissionsMap | null>(null);
  const [pending, setPending] = useState<PendingAction[]>([]);
  const [pttBusy, setPttBusy] = useState<boolean>(false);
  const [ttsBusy, setTtsBusy] = useState<boolean>(false);

  const refresh = () => {
    getHardwareInfo()
      .then((h) => setHwInfo(h))
      .catch((err) => console.error("Failed to fetch hardware info:", err));
    getLLMStatus()
      .then((l) => setLlm(l))
      .catch((err) => console.error("Failed to fetch LLM status:", err));
    getVoiceStatus()
      .then((v) => setVoice(v))
      .catch((err) => console.error("Failed to fetch voice status:", err));
    getPermissions()
      .then((p) => setPerms(p))
      .catch((err) => console.error("Failed to fetch permissions:", err));
    getPendingActions()
      .then((pend) => setPending(pend))
      .catch((err) => console.error("Failed to fetch pending actions:", err));
  };

  useEffect(() => {
    refresh();
  }, []);

  const handlePTT = async () => {
    setPttBusy(true);
    try {
      const res = await triggerPushToTalk();
      if (!res.ok) {
        toaster.toast({
          title: res.denied ? "gAIben Permission Denied" : "gAIben Voice",
          body: res.error || "Push-to-Talk failed.",
        });
      } else {
        toaster.toast({
          title: "gAIben Heard",
          body: res.transcript || "Command processed.",
        });
      }
      await refresh();
    } finally {
      setPttBusy(false);
    }
  };

  const handleTestVoice = async () => {
    setTtsBusy(true);
    try {
      const res = await testGabenVoice();
      toaster.toast({
        title: res.ok ? "gAIben Voice Test" : "gAIben TTS Blocked",
        body: res.ok
          ? `Spoke via local Piper (${res.voice}).`
          : res.error || "Enable Local Voice Output in Permissions.",
      });
    } finally {
      setTtsBusy(false);
    }
  };

  const handleWakeWordToggle = async (word: string, enabled: boolean) => {
    const res = await setWakeWord(word, enabled);
    if (!res.ok && res.error) {
      toaster.toast({ title: "gAIben Wake Word", body: res.error });
    }
    await refresh();
  };

  const handleApprove = async (id: string) => {
    const res = await approveAction(id);
    toaster.toast({
      title: res.ok ? "gAIben Executed" : "gAIben Blocked",
      body: res.ok ? "Action executed." : res.error || "Action blocked.",
    });
    await refresh();
  };

  const handleReject = async (id: string) => {
    await rejectAction(id);
    await refresh();
  };

  return (
    <div>
      <PanelSection title="gAIben Status">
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
            <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 700 }}>
              <span>{hwInfo ? hwInfo.hardware.device_name : "Detecting hardware..."}</span>
              <span style={{ color: llm?.running ? "#66bb6a" : "#ffb74d" }}>
                {llm?.running ? (llm.healthy ? "LLM Ready" : "Starting") : "LLM Stopped"}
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
              Sidecar: 127.0.0.1:8080 (Air-gapped loopback) • PTT Chord:{" "}
              {voice?.ptt_chord || "Steam + L4"}
            </div>
          </div>
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem layout="below" onClick={handlePTT} disabled={pttBusy}>
            {pttBusy ? "Listening (Local Mic)..." : "Push-to-Talk (Speak Command)"}
          </ButtonItem>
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
                padding: "8px",
                marginBottom: "6px",
                borderRadius: "6px",
                background: "rgba(255, 183, 77, 0.12)",
                border: "1px solid rgba(255, 183, 77, 0.35)",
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
              padding: "8px",
              borderRadius: "6px",
              background: "rgba(255, 255, 255, 0.05)",
              width: "100%",
              minHeight: "48px",
            }}
          >
            {voice?.last_wake_word && (
              <div style={{ fontSize: "10px", color: "#66bb6a", marginBottom: "2px" }}>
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
