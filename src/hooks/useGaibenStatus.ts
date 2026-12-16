import { useCallback, useEffect, useState } from "react";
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
  sendTextPrompt,
  setTtsVolume,
  setWakeWord,
  testGabenVoice,
  triggerPushToTalk,
  VoiceStatus,
} from "../api";

export function useGaibenStatus() {
  const [hwInfo, setHwInfo] = useState<HardwareResponse | null>(null);
  const [llm, setLlm] = useState<LLMStatus | null>(null);
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [perms, setPerms] = useState<PermissionsMap | null>(null);
  const [pending, setPending] = useState<PendingAction[]>([]);
  const [pttBusy, setPttBusy] = useState<boolean>(false);
  const [ttsBusy, setTtsBusy] = useState<boolean>(false);
  const [promptBusy, setPromptBusy] = useState<boolean>(false);

  const refresh = useCallback(() => {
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
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const handlePTT = useCallback(async () => {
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
      refresh();
    } finally {
      setPttBusy(false);
    }
  }, [refresh]);

  const handleTestVoice = useCallback(async () => {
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
  }, []);

  const handleWakeWordToggle = useCallback(
    async (word: string, enabled: boolean) => {
      const res = await setWakeWord(word, enabled);
      if (!res.ok && res.error) {
        toaster.toast({ title: "gAIben Wake Word", body: res.error });
      }
      refresh();
    },
    [refresh]
  );

  const handleApprove = useCallback(
    async (id: string) => {
      const res = await approveAction(id);
      toaster.toast({
        title: res.ok ? "gAIben" : "gAIben Blocked",
        body: res.ok
          ? res.reply || "Action executed."
          : res.error || "Action blocked.",
      });
      refresh();
    },
    [refresh]
  );

  const handleReject = useCallback(
    async (id: string) => {
      await rejectAction(id);
      refresh();
    },
    [refresh]
  );

  const handleSendTextPrompt = useCallback(
    async (text: string) => {
      const cleaned = text.trim();
      if (!cleaned) return false;
      setPromptBusy(true);
      try {
        const res = await sendTextPrompt(cleaned);
        if (!res.ok) {
          toaster.toast({
            title: "gAIben",
            body: res.error || "Prompt failed.",
          });
          return false;
        }
        if (res.pending_actions) {
          setPending(res.pending_actions);
        }
        refresh();
        return true;
      } catch (err) {
        toaster.toast({ title: "gAIben Error", body: String(err) });
        return false;
      } finally {
        setPromptBusy(false);
      }
    },
    [refresh]
  );

  const handleTtsVolumeChange = useCallback(async (percent: number) => {
    setVoice((prev) =>
      prev ? { ...prev, tts: { ...prev.tts, volume_percent: percent } } : prev
    );
    try {
      await setTtsVolume(percent);
    } catch (err) {
      console.error("Failed to save TTS volume:", err);
    }
  }, []);

  return {
    hwInfo,
    llm,
    voice,
    perms,
    pending,
    pttBusy,
    ttsBusy,
    promptBusy,
    refresh,
    handlePTT,
    handleSendTextPrompt,
    handleTestVoice,
    handleTtsVolumeChange,
    handleWakeWordToggle,
    handleApprove,
    handleReject,
  };
}
