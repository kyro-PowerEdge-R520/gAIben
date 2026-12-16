import { useCallback, useEffect, useState } from "react";
import { toaster } from "@decky/api";
import {
  BetaUpdateResult,
  BuildInfo,
  cancelDownload,
  getBuildInfo,
  getHardwareInfo,
  getLLMStatus,
  getSetupStatus,
  HardwareResponse,
  LLMStatus,
  resetAllSettings,
  runBetaUpdate,
  selectModel,
  setGabenPersona,
  setGeminiApiKey,
  setGeminiModel,
  setHardwareMode,
  setLLMProvider,
  SetupStatus,
  startDownload,
  startLLMServer,
  stopLLMServer,
  testGeminiConnection,
} from "../api";

export function useModelSetup() {
  const [hwInfo, setHwInfo] = useState<HardwareResponse | null>(null);
  const [llmStatus, setLlmStatus] = useState<LLMStatus | null>(null);
  const [setupStatus, setSetupStatus] = useState<SetupStatus | null>(null);
  const [buildInfo, setBuildInfo] = useState<BuildInfo | null>(null);
  const [busy, setBusy] = useState<boolean>(false);
  const [updating, setUpdating] = useState<boolean>(false);
  const [confirmUpdate, setConfirmUpdate] = useState<boolean>(false);
  const [updateResult, setUpdateResult] = useState<BetaUpdateResult | null>(null);
  const [confirmReset, setConfirmReset] = useState<boolean>(false);
  const [resetting, setResetting] = useState<boolean>(false);
  const [testingGemini, setTestingGemini] = useState<boolean>(false);
  const [geminiTestResult, setGeminiTestResult] = useState<{ ok: boolean; message: string } | null>(
    null
  );

  const refreshAll = useCallback(() => {
    getHardwareInfo()
      .then((hw) => setHwInfo(hw))
      .catch((err) => console.error("Failed to fetch hardware info:", err));
    getLLMStatus()
      .then((llm) => setLlmStatus(llm))
      .catch((err) => console.error("Failed to fetch LLM status:", err));
    getSetupStatus()
      .then((setup) => setSetupStatus(setup))
      .catch((err) => console.error("Failed to fetch setup status:", err));
    getBuildInfo()
      .then((info) => setBuildInfo(info))
      .catch((err) => console.error("Failed to fetch build info:", err));
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  // Poll setup progress only while an active user-initiated download is running
  useEffect(() => {
    if (!setupStatus?.download_progress.running) return;
    const timer = setInterval(() => {
      getSetupStatus()
        .then((s) => setSetupStatus(s))
        .catch(() => {});
    }, 1500);
    return () => clearInterval(timer);
  }, [setupStatus?.download_progress.running]);

  const handleModeChange = useCallback(
    async (mode: string) => {
      setBusy(true);
      try {
        const res = await setHardwareMode(mode);
        if (!res.ok && res.error) {
          toaster.toast({ title: "gAIben", body: res.error });
        }
        refreshAll();
      } finally {
        setBusy(false);
      }
    },
    [refreshAll]
  );

  const handleModelChange = useCallback(
    async (modelId: string) => {
      await selectModel(modelId);
      refreshAll();
    },
    [refreshAll]
  );

  const handlePersonaToggle = useCallback(
    async (enabled: boolean) => {
      await setGabenPersona(enabled);
      refreshAll();
    },
    [refreshAll]
  );

  const handleStartStop = useCallback(async () => {
    setBusy(true);
    try {
      if (llmStatus?.running && llmStatus.managed_by_gaiben) {
        await stopLLMServer();
        toaster.toast({ title: "gAIben Ollama", body: "Plugin-managed Ollama stopped." });
      } else {
        const res = await startLLMServer();
        toaster.toast({
          title: "gAIben Ollama",
          body: res.ok
            ? "Local Ollama ready on 127.0.0.1:11434."
            : res.error || "Could not start Ollama.",
        });
      }
      refreshAll();
    } finally {
      setBusy(false);
    }
  }, [llmStatus?.running, refreshAll]);

  const handleDownloadRecommended = useCallback(async () => {
    if (!hwInfo) return;
    const items = [
      "ollama-runtime",
      "bin-piper",
      "bin-whisper-cli",
      "stt-whisper-tiny-en",
      "voice-fallback-onnx",
      "voice-fallback-json",
      hwInfo.active_profile.recommended_model_id,
    ];
    const res = await startDownload(items);
    toaster.toast({
      title: "gAIben Setup",
      body: res.ok
        ? `Installing local runtime & pulling ${hwInfo.active_profile.recommended_model_id}...`
        : res.error || "Download failed to start.",
    });
    refreshAll();
  }, [hwInfo, refreshAll]);

  const handleDownloadVoiceOnly = useCallback(async () => {
    const items = [
      "bin-piper",
      "bin-whisper-cli",
      "stt-whisper-tiny-en",
      "voice-fallback-onnx",
      "voice-fallback-json",
    ];
    const res = await startDownload(items);
    toaster.toast({
      title: "gAIben Voice Setup",
      body: res.ok
        ? "Downloading local Piper TTS & Whisper STT..."
        : res.error || "Download failed to start.",
    });
    refreshAll();
  }, [refreshAll]);

  const handleProviderChange = useCallback(
    async (provider: "ollama" | "gemini") => {
      setBusy(true);
      setGeminiTestResult(null);
      try {
        const res = await setLLMProvider(provider);
        if (!res.ok && res.error) {
          toaster.toast({ title: "gAIben Provider", body: res.error });
        }
        refreshAll();
      } finally {
        setBusy(false);
      }
    },
    [refreshAll]
  );

  const handleGeminiModelChange = useCallback(
    async (model: string) => {
      await setGeminiModel(model);
      refreshAll();
    },
    [refreshAll]
  );

  const handleSaveGeminiApiKey = useCallback(
    async (apiKey: string) => {
      const res = await setGeminiApiKey(apiKey);
      toaster.toast({
        title: "gAIben Gemini API Key",
        body: res.gemini_api_key_set
          ? `Saved (${res.gemini_api_key_masked}).`
          : "API key cleared.",
      });
      setGeminiTestResult(null);
      refreshAll();
    },
    [refreshAll]
  );

  const handleTestGemini = useCallback(async () => {
    setTestingGemini(true);
    setGeminiTestResult(null);
    try {
      const res = await testGeminiConnection();
      const msg = res.ok
        ? `Connected to ${res.model}: "${res.reply}"`
        : res.error || "Connection failed.";
      setGeminiTestResult({ ok: res.ok, message: msg });
      toaster.toast({
        title: res.ok ? "Gemini Connected" : res.denied ? "Permission Required" : "Gemini Error",
        body: msg,
      });
    } finally {
      setTestingGemini(false);
    }
  }, []);

  const handleCancelDownload = useCallback(async () => {
    await cancelDownload();
    refreshAll();
  }, [refreshAll]);

  const handleBetaUpdate = useCallback(async () => {
    if (!confirmUpdate) {
      setConfirmUpdate(true);
      setUpdateResult(null);
      return;
    }
    setConfirmUpdate(false);
    setUpdating(true);
    setUpdateResult(null);
    try {
      const res = await runBetaUpdate();
      setUpdateResult(res);
      toaster.toast({
        title: res.ok ? "gAIben Beta Updated" : "gAIben Beta Update Failed",
        body: res.ok
          ? `Updated to commit ${res.commit || "latest"}.`
          : res.error || "Update failed. Check terminal output.",
      });
      refreshAll();
    } catch (err) {
      setUpdateResult({ ok: false, error: String(err) });
    } finally {
      setUpdating(false);
    }
  }, [confirmUpdate, refreshAll]);

  const cancelBetaUpdateConfirm = useCallback(() => {
    setConfirmUpdate(false);
  }, []);

  const handleResetAllSettings = useCallback(
    async (onReset?: () => void) => {
      if (!confirmReset) {
        setConfirmReset(true);
        return;
      }
      setConfirmReset(false);
      setResetting(true);
      try {
        const res = await resetAllSettings();
        if (res.ok) {
          toaster.toast({
            title: "gAIben Settings Reset",
            body: "All settings and permissions reset to defaults. Launching walkthrough...",
          });
          if (onReset) {
            onReset();
          }
        }
      } catch (err) {
        toaster.toast({ title: "gAIben Reset Failed", body: String(err) });
      } finally {
        setResetting(false);
      }
    },
    [confirmReset]
  );

  const cancelResetConfirm = useCallback(() => {
    setConfirmReset(false);
  }, []);

  return {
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
    testingGemini,
    geminiTestResult,
    refreshAll,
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
    handleBetaUpdate,
    cancelBetaUpdateConfirm,
    handleResetAllSettings,
    cancelResetConfirm,
  };
}
