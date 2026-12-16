import { callable } from "@decky/api";

export interface HardwareSpecs {
  device_name: string;
  device_family: string;
  is_handheld: boolean;
  sys_vendor: string;
  product_name: string;
  ram_gb: number;
  vram_gb: number;
  is_dedicated_vram: boolean;
  cpu_threads: number;
  recommended_mode: string;
}

export interface ModeProfile {
  id: string;
  label: string;
  subtitle: string;
  target_hardware: string;
  recommended_model_id: string;
  recommended_model_label: string;
  ollama_keep_alive: string;
  num_ctx: number;
  num_threads: number;
  idle_unload_seconds: number;
  gpu_offload: boolean;
  supports_vision: boolean;
}

export interface HardwareResponse {
  hardware: HardwareSpecs;
  mode_override: string;
  active_profile: ModeProfile;
  available_profiles: ModeProfile[];
}

export interface HealthResponse {
  status: string;
  plugin: string;
  version: string;
  active_mode: string;
  mode_override: string;
  runtime_dir: string;
  settings_dir: string;
  audit_event_count: number;
  llm_running?: boolean;
}

export interface PermissionsMap {
  mic_access: boolean;
  wake_word_listening: boolean;
  tts_output: boolean;
  screen_vision: boolean;
  gamescope_control: boolean;
  audio_control: boolean;
  system_telemetry: boolean;
  internet_research: boolean;
  cloud_llm: boolean;
  require_confirmation: boolean;
}

export type PermissionKey = keyof PermissionsMap;

export interface SetPermissionResponse {
  ok: boolean;
  error?: string;
  permissions: PermissionsMap;
}

export interface AuditEvent {
  id: string;
  timestamp: number;
  category: string;
  action: string;
  status: string;
  permission?: string | null;
  command?: string[] | null;
  details: Record<string, unknown>;
}

export interface GeminiModelOption {
  id: string;
  label: string;
}

export interface LLMStatus {
  running: boolean;
  healthy: boolean;
  pid: number | null;
  managed_by_gaiben: boolean;
  ollama_source: "system" | "plugin_local" | "missing";
  ollama_path: string | null;
  bind_address: string;
  model_name: string | null;
  active_mode: string | null;
  keep_alive: string;
  idle_unload_seconds: number;
  idle_elapsed_seconds: number;
  provider: "ollama" | "gemini";
  gemini_model: string;
  gemini_models: GeminiModelOption[];
  gemini_api_key_set: boolean;
  gemini_api_key_masked: string;
  cloud_llm_permitted: boolean;
  settings_path: string;
  gaben_persona: boolean;
  selected_model_id: string;
}

export interface InstalledModel {
  id: string;
  name: string;
  tier: string;
  path: string;
  size_mb: number;
  installed: boolean;
}

export interface DownloadProgress {
  running: boolean;
  current_item: string;
  completed_items: string[];
  skipped_items?: string[];
  failed_item: string;
  bytes_downloaded: number;
  total_bytes: number;
  percent: number;
  status_message?: string;
  error: string;
}

export interface SetupStatus {
  runtime_dir: string;
  ollama_source: "system" | "plugin_local" | "missing";
  binaries: {
    ollama: boolean;
    whisper_cli: boolean;
    piper: boolean;
  };
  stt_model_installed: boolean;
  gaben_voice: {
    detected: boolean;
    onnx_path: string | null;
    config_path: string | null;
    expected_dir: string;
  };
  fallback_voice: {
    detected: boolean;
    onnx_path: string | null;
    config_path: string | null;
  };
  models: InstalledModel[];
  download_progress: DownloadProgress;
}

export interface PendingAction {
  id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  summary: string;
  source: string;
  created_at: number;
}

export interface SuggestionItem {
  id: string;
  title: string;
  reason: string;
  tool_name: string;
  arguments: Record<string, unknown>;
}

export interface SuggestionsResponse {
  ok: boolean;
  denied?: boolean;
  error?: string;
  telemetry?: {
    active_app_id: string | null;
    max_temp_c: number | null;
    battery: {
      present: boolean;
      percent: number | null;
      status: string;
      power_watts: number | null;
    };
  };
  suggestions: SuggestionItem[];
}

export interface VoiceStatus {
  recording: boolean;
  wake_listener_running: boolean;
  evdev_listener_running: boolean;
  ptt_chord: string;
  wake_words: Record<string, boolean>;
  last_transcript: string;
  last_reply: string;
  last_wake_word: string;
  pw_record_available: boolean;
  whisper_installed: boolean;
  tts: {
    piper_installed: boolean;
    pw_play_available: boolean;
    active_voice: string;
    voice_model_ready: boolean;
    tts_permitted: boolean;
    volume_percent: number;
  };
}

// Phase 1 RPCs
export const getHealth = callable<[], HealthResponse>("get_health");
export const getHardwareInfo = callable<[], HardwareResponse>("get_hardware_info");
export const setHardwareMode = callable<
  [mode: string],
  { ok: boolean; error?: string; mode_override?: string; active_profile?: ModeProfile }
>("set_hardware_mode");
export const getPermissions = callable<[], PermissionsMap>("get_permissions");
export const setPermission = callable<
  [key: PermissionKey, value: boolean],
  SetPermissionResponse
>("set_permission");
export const getAuditLog = callable<[limit: number, category: string], AuditEvent[]>(
  "get_audit_log"
);
export const clearAuditLog = callable<[], { ok: boolean }>("clear_audit_log");

// Phase 2 RPCs
export const getLLMStatus = callable<[], LLMStatus>("get_llm_status");
export const setLLMProvider = callable<
  [provider: "ollama" | "gemini"],
  { ok: boolean; error?: string; provider?: string }
>("set_llm_provider");
export const setGeminiModel = callable<
  [model: string],
  { ok: boolean; error?: string; gemini_model?: string }
>("set_gemini_model");
export const setGeminiApiKey = callable<
  [api_key: string],
  { ok: boolean; gemini_api_key_set: boolean; gemini_api_key_masked: string }
>("set_gemini_api_key");
export const testGeminiConnection = callable<
  [],
  { ok: boolean; denied?: boolean; error?: string; model?: string; reply?: string }
>("test_gemini_connection");
export const setGabenPersona = callable<[enabled: boolean], { ok: boolean; gaben_persona: boolean }>(
  "set_gaben_persona"
);
export const selectModel = callable<[model_id: string], { ok: boolean; selected_model_id: string }>(
  "select_model"
);
export const startLLMServer = callable<[], { ok: boolean; error?: string; status?: LLMStatus }>(
  "start_llm_server"
);
export const stopLLMServer = callable<[], { ok: boolean }>("stop_llm_server");
export const getSetupStatus = callable<[], SetupStatus>("get_setup_status");
export const startDownload = callable<
  [item_ids: string[]],
  { ok: boolean; error?: string; queued?: string[] }
>("start_download");
export const cancelDownload = callable<[], { ok: boolean }>("cancel_download");

// Phase 3 RPCs
export const getPendingActions = callable<[], PendingAction[]>("get_pending_actions");
export const proposeAction = callable<
  [tool_name: string, args: Record<string, unknown>],
  {
    ok: boolean;
    queued?: boolean;
    error?: string;
    pending_action?: PendingAction;
    result?: Record<string, unknown>;
  }
>("propose_action");
export const approveAction = callable<
  [action_id: string],
  { ok: boolean; denied?: boolean; error?: string; reply?: string }
>("approve_action");
export const rejectAction = callable<[action_id: string], { ok: boolean }>("reject_action");
export const getSuggestions = callable<[], SuggestionsResponse>("get_suggestions");
export const sendTextPrompt = callable<
  [prompt: string],
  { ok: boolean; error?: string; reply?: string; pending_actions?: PendingAction[] }
>("send_text_prompt");

export interface BuildInfo {
  version: string;
  commit: string;
  repo_dir: string;
  built_at?: number;
}

// Phase 4 RPCs
export const getVoiceStatus = callable<[], VoiceStatus>("get_voice_status");
export const setWakeWord = callable<
  [word: string, enabled: boolean],
  { ok: boolean; error?: string; wake_words: Record<string, boolean> }
>("set_wake_word");
export const triggerPushToTalk = callable<
  [],
  { ok: boolean; denied?: boolean; error?: string; transcript?: string }
>("trigger_push_to_talk");
export const testGabenVoice = callable<
  [],
  { ok: boolean; denied?: boolean; error?: string; voice?: string }
>("test_gaben_voice");
export const setTtsVolume = callable<
  [percent: number],
  { ok: boolean; tts_volume_percent: number }
>("set_tts_volume");

// Build Info & Diagnostic Logs RPCs
export interface RecentLogsResponse {
  path: string;
  lines: string[];
}

export const getBuildInfo = callable<[], BuildInfo>("get_build_info");
export const getRecentLogs = callable<[lines: number], RecentLogsResponse>("get_recent_logs");

// First-Run Walkthrough & Reset RPCs
export const getSetupCompleted = callable<[], { setup_completed: boolean }>(
  "get_setup_completed"
);
export const completeSetup = callable<[], { ok: boolean; setup_completed: boolean }>(
  "complete_setup"
);
export const resetAllSettings = callable<
  [],
  { ok: boolean; setup_completed: boolean; permissions: PermissionsMap }
>("reset_all_settings");
