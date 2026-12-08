/**
 * UI -> agent bridge.
 *
 * In the Tauri desktop app, commands are invoked through native IPC with
 * camelCase argument keys (Tauri v2 maps them to Rust parameter names).
 * For local browser preview only, a dev-only HTTP fallback talks to the same
 * Python bridge; it is disabled in production builds and never ships a token.
 */
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type {
  AgentControlRecord,
  AgentSettings,
  AvailableModel,
  AnsweredQuestion,
  ClarifyResult,
  ImprovedPrompt,
  Job,
  JobTemplate,
  LocalModelSettings,
  ModelActionResult,
  ModelCatalogItem,
  ModelPullJob,
  ModelPullStatus,
  ModelRouting,
  Personality,
  SchedulingSettings,
  VoiceStatus,
  RootsSettings,
  AutomationRecord,
  AutomationRunRecord,
  AutonomyRule,
  CalendarEventRecord,
  CalendarMode,
  ChatEvent,
  ChatRequest,
  ChatResponse,
  CompanionSettings,
  ConversationContext,
  ConversationSummary,
  DesktopContext,
  GoogleConnectResponse,
  GoogleConnectorStatus,
  MCPOAuthFinish,
  MCPOAuthStart,
  MCPServerSummary,
  MCPToolSummary,
  ManageSleepReport,
  MemoryProposalRecord,
  MemoryRecord,
  MessageRecord,
  MobileDeviceSummary,
  MonitoringSettings,
  NotificationRecord,
  ShellStatus,
  TaskDetail,
  TaskSummary,
} from "@personal-agent/contracts";

const BASE = "http://127.0.0.1:8787";
const isTauri =
  typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

/** Local event bus standing in for Tauri events during browser preview. */
const browserListeners = new Set<(event: ChatEvent) => void>();

async function http<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = import.meta.env.VITE_AGENT_SESSION_TOKEN;
  if (!token) {
    throw new Error(
      "Browser preview needs a session token. Start the app with .\\scripts\\dev.ps1",
    );
  }
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
  });
  if (!response.ok) {
    throw new Error(`agent bridge returned ${response.status}`);
  }
  return (await response.json()) as T;
}

async function bridge<T>(
  command: string,
  args: Record<string, unknown> = {},
): Promise<T> {
  if (isTauri) return invoke<T>(command, args);
  if (!import.meta.env.DEV) {
    throw new Error("This app requires the Tauri desktop runtime.");
  }

  switch (command) {
    case "get_status":
      return { version: "dev", mode: "companion", bridge: "connected" } as T;
    case "send_message":
      return http<T>("/chat", {
        method: "POST",
        body: JSON.stringify({
          message: args.message,
          conversationId: args.conversationId ?? undefined,
          seamless: args.seamless ?? false,
          fast: args.fast ?? false,
          planSteps: args.planSteps ?? [],
          resumeTaskId: args.resumeTaskId ?? undefined,
        }),
      });
    case "list_conversations":
      return http<T>("/conversations");
    case "get_conversation_messages":
      return http<T>(`/conversations/${args.conversationId}/messages`);
    case "list_model_catalog":
      return http<T>("/models/catalog");
    case "start_model_pull":
      return http<T>("/models/pull/start", {
        method: "POST",
        body: JSON.stringify({ name: args.name }),
      });
    case "get_model_pull_status":
      return http<T>(`/models/pull/status/${encodeURIComponent(args.jobId as string)}`);
    case "pull_model":
      return http<T>("/models/pull", {
        method: "POST",
        body: JSON.stringify({ name: args.name }),
      });
    case "remove_model":
      return http<T>(`/models/${encodeURIComponent(args.name as string)}`, {
        method: "DELETE",
      });
    case "get_voice_status":
      return http<T>("/voice/status");
    case "transcribe_audio":
      return http<T>("/voice/transcribe", {
        method: "POST",
        body: JSON.stringify({ audio: args.audio, extension: args.extension }),
      });
    case "synthesize_speech": {
      // Native command returns base64; browser preview reads raw WAV bytes.
      const response = await fetch(`${BASE}/voice/synthesize`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${import.meta.env.VITE_AGENT_SESSION_TOKEN}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ text: args.text }),
      });
      const bytes = new Uint8Array(await response.arrayBuffer());
      let binary = "";
      bytes.forEach((byte) => (binary += String.fromCharCode(byte)));
      return btoa(binary) as T;
    }
    case "get_agent_control":
      return http<T>("/agent/control");
    case "set_agent_control":
      return http<T>("/agent/control", {
        method: "POST",
        body: JSON.stringify({ paused: args.paused, reason: args.reason ?? "" }),
      });
    case "prompt_improver_questions":
      return http<T>("/prompt-improver/questions", {
        method: "POST",
        body: JSON.stringify({ prompt: args.prompt }),
      });
    case "prompt_improver_improve":
      return http<T>("/prompt-improver/improve", {
        method: "POST",
        body: JSON.stringify({ prompt: args.prompt, answers: args.answers ?? [] }),
      });
    case "list_jobs":
      return http<T>("/jobs");
    case "list_job_templates":
      return http<T>("/jobs/templates");
    case "create_job":
      return http<T>("/jobs", {
        method: "POST",
        body: JSON.stringify(args.value),
      });
    case "approve_job":
      return http<T>(`/jobs/${args.jobId}/approve`, { method: "POST" });
    case "pause_job":
      return http<T>(`/jobs/${args.jobId}/pause`, { method: "POST" });
    case "resume_job":
      return http<T>(`/jobs/${args.jobId}/resume`, { method: "POST" });
    case "cancel_job":
      return http<T>(`/jobs/${args.jobId}/cancel`, { method: "POST" });
    case "get_local_model":
      return http<T>("/settings/local-model");
    case "list_installed_local_models":
      return http<T>("/settings/local-model/available");
    case "set_local_model":
      return http<T>("/settings/local-model", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "get_autonomy_rules":
      return http<T>("/settings/autonomy-rules");
    case "set_autonomy_rules":
      return http<T>("/settings/autonomy-rules", {
        method: "PUT",
        body: JSON.stringify({ rules: args.rules }),
      });
    case "get_companion":
      return http<T>("/settings/companion");
    case "set_companion":
      return http<T>("/settings/companion", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "set_companion_visible":
      return undefined as T;
    case "set_companion_preset":
      return undefined as T;
    case "resume_task":
      return http<T>(`/tasks/${args.taskId}/resume`, { method: "POST" });
    case "get_desktop_context":
      return http<T>("/desktop/context");
    case "get_conversation_context":
      return http<T>(`/conversations/${args.conversationId}/context`);
    case "decide_approval":
      return http<T>(`/approvals/${args.approvalId}/decide`, {
        method: "POST",
        body: JSON.stringify({
          approved: args.approved,
          remember: args.remember,
        }),
      });
    case "list_tasks":
      return http<T>("/tasks");
    case "get_task":
      return http<T>(`/tasks/${args.taskId}`);
    case "cancel_task":
      return http<T>(`/tasks/${args.taskId}/cancel`, { method: "POST" });
    case "list_memories":
      return http<T>("/memories");
    case "update_memory":
      return http<T>(`/memories/${args.memoryId}`, {
        method: "PATCH",
        body: JSON.stringify({ content: args.content }),
      });
    case "delete_memory":
      return http<T>(`/memories/${args.memoryId}`, { method: "DELETE" });
    case "supersede_memory":
      return http<T>(`/memories/${args.memoryId}/supersede`, {
        method: "POST",
        body: JSON.stringify({ content: args.content }),
      });
    case "list_memory_proposals":
      return http<T>("/memories/proposals");
    case "manage_sleep":
      return http<T>("/memories/manage/sleep", { method: "POST" });
    case "approve_memory_proposal":
      return http<T>(`/memories/proposals/${args.proposalId}/approve`, {
        method: "POST",
      });
    case "reject_memory_proposal":
      return http<T>(`/memories/proposals/${args.proposalId}/reject`, {
        method: "POST",
      });
    case "google_connector_status":
      return http<T>("/connectors/google/status");
    case "google_set_client_id":
      return http<T>("/connectors/google/client-id", {
        method: "POST",
        body: JSON.stringify({ clientId: args.clientId }),
      });
    case "google_set_client_secret":
      return http<T>("/connectors/google/client-secret", {
        method: "POST",
        body: JSON.stringify({ clientSecret: args.clientSecret }),
      });
    case "google_connect":
      return http<T>("/connectors/google/connect", { method: "POST" });
    case "google_finish":
      return http<T>("/connectors/google/finish", {
        method: "POST",
        body: JSON.stringify({ state: args.state }),
      });
    case "google_disconnect":
      return http<T>("/connectors/google/disconnect", { method: "POST" });
    case "get_personality":
      return http<T>("/settings/personality");
    case "set_personality":
      return http<T>("/settings/personality", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "get_scheduling":
      return http<T>("/settings/scheduling");
    case "set_scheduling":
      return http<T>("/settings/scheduling", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "get_roots":
      return http<T>("/settings/roots");
    case "set_roots":
      return http<T>("/settings/roots", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "get_model_routing":
      return http<T>("/settings/models");
    case "set_model_routing":
      return http<T>("/settings/models", {
        method: "PUT",
        body: JSON.stringify(args.value),
      });
    case "list_available_models":
      return http<T>("/settings/models/available");
    case "get_settings":
      return http<T>("/settings");
    case "set_kilo_key":
      return http<T>("/settings/kilo-key", {
        method: "POST",
        body: JSON.stringify({ key: args.key }),
      });
    case "get_monitoring":
      return http<T>("/monitoring");
    case "set_monitoring":
      return http<T>("/monitoring", {
        method: "PATCH",
        body: JSON.stringify({ [String(args.metric)]: args.enabled }),
      });
    case "get_pair_code":
      return http<T>("/mobile/pair-code");
    case "list_mobile_devices":
      return http<T>("/mobile/devices");
    case "list_automations":
      return http<T>("/automations");
    case "create_automation":
      return http<T>("/automations", {
        method: "POST",
        body: JSON.stringify({
          name: args.name,
          trigger_kind: args.triggerKind,
          trigger_value: args.triggerValue,
          action_kind: args.actionKind,
          action_value: args.actionValue,
        }),
      });
    case "update_automation":
      return http<T>(`/automations/${args.automationId}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled: args.enabled, status: args.status }),
      });
    case "delete_automation":
      return http<T>(`/automations/${args.automationId}`, { method: "DELETE" });
    case "run_automation":
      return http<T>(`/automations/${args.automationId}/run`, { method: "POST" });
    case "list_automation_runs":
      return http<T>("/automation-runs");
    case "list_notifications":
      return http<T>("/notifications");
    case "delete_notification":
      return http<T>(`/notifications/${args.notificationId}`, { method: "DELETE" });
    case "list_calendar_events":
      return http<T>("/calendar/events");
    case "get_calendar_mode":
      return http<T>("/calendar/mode");
    case "set_calendar_mode":
      return http<T>("/calendar/mode", {
        method: "PATCH",
        body: JSON.stringify({ mode: args.mode }),
      });
    case "list_mcp_servers":
      return http<T>("/mcp/servers");
    case "add_mcp_server":
      return http<T>("/mcp/servers", {
        method: "POST",
        body: JSON.stringify({
          name: args.name,
          command: args.command,
          args: JSON.parse(String(args.args)),
          transport: args.transport ?? "stdio",
          url: args.url ?? null,
          token: args.token ?? null,
        }),
      });
    case "remove_mcp_server":
      return http<T>(`/mcp/servers/${args.serverId}`, { method: "DELETE" });
    case "test_mcp_server":
      return http<T>(`/mcp/servers/${args.serverId}/test`, { method: "POST" });
    case "reconnect_mcp_server":
      return http<T>(`/mcp/servers/${args.serverId}/reconnect`, { method: "POST" });
    case "disconnect_mcp_server":
      return http<T>(`/mcp/servers/${args.serverId}/disconnect`, { method: "POST" });
    case "check_mcp_server":
      return http<T>(`/mcp/servers/${args.serverId}/check`, { method: "POST" });
    case "start_mcp_oauth":
      return http<T>(`/mcp/servers/${args.serverId}/oauth/start`, { method: "POST" });
    case "finish_mcp_oauth":
      return http<T>(`/mcp/servers/${args.serverId}/oauth/finish`, { method: "POST" });
    case "cancel_mcp_oauth":
      return http<T>(`/mcp/servers/${args.serverId}/oauth/cancel`, { method: "POST" });
    case "list_mcp_tools":
      return http<T>("/mcp/tools");
    case "set_mcp_tool":
      return http<T>(`/mcp/tools/${args.toolId}`, {
        method: "PATCH",
        body: JSON.stringify({
          enabled: args.enabled,
          permission: args.permission,
        }),
      });
    default:
      throw new Error(`Unknown command in browser preview: ${command}`);
  }
}

export function getShellStatus(): Promise<ShellStatus> {
  return bridge<ShellStatus>("get_status");
}

export async function sendMessage(
  request: ChatRequest,
): Promise<ChatResponse> {
  if (isTauri) {
    return bridge<ChatResponse>("send_message", {
      message: request.message,
      conversationId: request.conversationId ?? null,
      seamless: request.seamless ?? false,
      fast: request.fast ?? false,
      planSteps: request.planSteps ?? [],
      resumeTaskId: request.resumeTaskId ?? null,
    });
  }
  if (!import.meta.env.DEV) {
    throw new Error("This app requires the Tauri desktop runtime.");
  }

  const token = import.meta.env.VITE_AGENT_SESSION_TOKEN;
  if (!token) {
    throw new Error(
      "Browser preview needs a session token. Start the app with .\\scripts\\dev.ps1",
    );
  }
  const response = await fetch(`${BASE}/chat/stream`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      message: request.message,
      conversationId: request.conversationId ?? undefined,
    }),
  });
  if (!response.ok || !response.body) {
    throw new Error(`agent bridge returned ${response.status}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let reply = "";
  let conversationId = request.conversationId ?? "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    for (;;) {
      const end = buffer.indexOf("\n\n");
      if (end < 0) break;
      const frame = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = frame.split("\n").find((line) => line.startsWith("data:"));
      if (!data) continue;
      const event = JSON.parse(data.slice(5).trim()) as ChatEvent;
      browserListeners.forEach((listener) => listener(event));
      if (event.type === "delta") reply += event.text;
      if (event.type === "done") conversationId = event.conversationId;
    }
  }
  return { reply, conversationId };
}

/** Tauri streams events; browser preview uses a local event bus. */
export async function subscribeChatEvents(
  onEvent: (event: ChatEvent) => void,
): Promise<() => void> {
  if (!isTauri) {
    browserListeners.add(onEvent);
    return () => {
      browserListeners.delete(onEvent);
    };
  }
  return listen<string>("chat-event", (received) => {
    try {
      onEvent(JSON.parse(received.payload) as ChatEvent);
    } catch {
      console.warn("ignoring malformed chat event", received.payload);
    }
  });
}

export function listConversations(): Promise<ConversationSummary[]> {
  return bridge<ConversationSummary[]>("list_conversations");
}

export function decideApproval(
  approvalId: string,
  approved: boolean,
  remember: boolean,
  scope: "once" | "task" | "always" = "once",
): Promise<void> {
  return bridge<void>("decide_approval", {
    approvalId,
    approved,
    remember,
    scope,
  });
}

/** OS notification; in browser preview it falls back to the Web Notification API. */
export async function notify(title: string, body: string): Promise<void> {
  if (isTauri) {
    await invoke("notify", { title, body });
    return;
  }
  if ("Notification" in window && Notification.permission === "granted") {
    new Notification(title, { body });
  }
}

export function getLocalModel(): Promise<LocalModelSettings> {
  return bridge<LocalModelSettings>("get_local_model");
}

/** Tags currently available on the local model server. */
export function listInstalledLocalModels(): Promise<string[]> {
  return bridge<string[]>("list_installed_local_models");
}

export function setLocalModel(value: LocalModelSettings): Promise<LocalModelSettings> {
  return bridge<LocalModelSettings>("set_local_model", { value });
}

export function resumeTask(taskId: string): Promise<void> {
  return bridge<void>("resume_task", { taskId });
}

export function getAgentControl(): Promise<AgentControlRecord> {
  return bridge<AgentControlRecord>("get_agent_control");
}

/** Global kill switch. Pausing also cancels work in flight. */
export function setAgentControl(
  paused: boolean,
  reason?: string,
): Promise<AgentControlRecord> {
  return bridge<AgentControlRecord>("set_agent_control", { paused, reason });
}

/** Optional, skippable questions that would make a rough prompt clearer. */
export function promptClarifyingQuestions(prompt: string): Promise<ClarifyResult> {
  return bridge<ClarifyResult>("prompt_improver_questions", { prompt });
}

/** Rewrite a rough prompt faithfully. No tools run; nothing is invented. */
export function promptImprove(
  prompt: string,
  answers: AnsweredQuestion[],
): Promise<ImprovedPrompt> {
  return bridge<ImprovedPrompt>("prompt_improver_improve", { prompt, answers });
}

export interface CreateJobInput {
  goal: string;
  workspace: string;
  maxSteps: number;
  deadlineMinutes: number;
  template: string;
}

/** Durable Cowork-lite jobs: create → approve plan → run/resume/pause. */
export function listJobs(): Promise<Job[]> {
  return bridge<Job[]>("list_jobs");
}

export function listJobTemplates(): Promise<JobTemplate[]> {
  return bridge<JobTemplate[]>("list_job_templates");
}

export function createJob(value: CreateJobInput): Promise<Job> {
  return bridge<Job>("create_job", { value });
}

export function approveJob(jobId: string): Promise<Job> {
  return bridge<Job>("approve_job", { jobId });
}

export function pauseJob(jobId: string): Promise<Job> {
  return bridge<Job>("pause_job", { jobId });
}

export function resumeJob(jobId: string): Promise<Job> {
  return bridge<Job>("resume_job", { jobId });
}

export function cancelJob(jobId: string): Promise<Job> {
  return bridge<Job>("cancel_job", { jobId });
}

export function getVoiceStatus(): Promise<VoiceStatus> {
  return bridge<VoiceStatus>("get_voice_status");
}

export function transcribeAudio(audio: string, extension: string): Promise<{ text: string }> {
  return bridge<{ text: string }>("transcribe_audio", { audio, extension });
}

export function synthesizeSpeech(text: string): Promise<string> {
  return bridge<string>("synthesize_speech", { text });
}

export function listModelCatalog(): Promise<ModelCatalogItem[]> {
  return bridge<ModelCatalogItem[]>("list_model_catalog");
}

export function startModelPull(name: string): Promise<ModelPullJob> {
  return bridge<ModelPullJob>("start_model_pull", { name });
}

export function getModelPullStatus(jobId: string): Promise<ModelPullStatus> {
  return bridge<ModelPullStatus>("get_model_pull_status", { jobId });
}

export function pullModel(name: string): Promise<ModelActionResult> {
  return bridge<ModelActionResult>("pull_model", { name });
}

export function removeModel(name: string): Promise<ModelActionResult> {
  return bridge<ModelActionResult>("remove_model", { name });
}

export function getDesktopContext(): Promise<DesktopContext> {
  return bridge<DesktopContext>("get_desktop_context");
}

export function getPersonality(): Promise<Personality> {
  return bridge<Personality>("get_personality");
}

export function setPersonality(value: Personality): Promise<Personality> {
  return bridge<Personality>("set_personality", { value });
}

export function getModelRouting(): Promise<ModelRouting> {
  return bridge<ModelRouting>("get_model_routing");
}

export function setModelRouting(value: ModelRouting): Promise<ModelRouting> {
  return bridge<ModelRouting>("set_model_routing", { value });
}

export function listAvailableModels(): Promise<AvailableModel[]> {
  return bridge<AvailableModel[]>("list_available_models");
}

export function getAutonomyRules(): Promise<AutonomyRule[]> {
  return bridge<AutonomyRule[]>("get_autonomy_rules");
}

export function setAutonomyRules(rules: AutonomyRule[]): Promise<AutonomyRule[]> {
  return bridge<AutonomyRule[]>("set_autonomy_rules", { rules });
}

export function getCompanion(): Promise<CompanionSettings> {
  return bridge<CompanionSettings>("get_companion");
}

export function setCompanion(value: CompanionSettings): Promise<CompanionSettings> {
  return bridge<CompanionSettings>("set_companion", { value });
}

export function setCompanionVisible(visible: boolean): Promise<void> {
  return bridge<void>("set_companion_visible", { visible });
}

/** Tell the companion window to re-render with a new design (Tauri only). */
export function applyCompanionPreset(preset: string): Promise<void> {
  return bridge<void>("set_companion_preset", { preset });
}

export function getScheduling(): Promise<SchedulingSettings> {
  return bridge<SchedulingSettings>("get_scheduling");
}

export function setScheduling(value: SchedulingSettings): Promise<SchedulingSettings> {
  return bridge<SchedulingSettings>("set_scheduling", { value });
}

export function getRoots(): Promise<RootsSettings> {
  return bridge<RootsSettings>("get_roots");
}

export function setRoots(value: RootsSettings): Promise<RootsSettings> {
  return bridge<RootsSettings>("set_roots", { value });
}

export function getConversationContext(conversationId: string): Promise<ConversationContext> {
  return bridge<ConversationContext>("get_conversation_context", { conversationId });
}

export function getGoogleStatus(): Promise<GoogleConnectorStatus> {
  return bridge<GoogleConnectorStatus>("google_connector_status");
}

export function setGoogleClientId(clientId: string): Promise<GoogleConnectorStatus> {
  return bridge<GoogleConnectorStatus>("google_set_client_id", { clientId });
}

export function setGoogleClientSecret(secret: string): Promise<GoogleConnectorStatus> {
  return bridge<GoogleConnectorStatus>("google_set_client_secret", {
    clientSecret: secret,
  });
}

export function beginGoogleConnect(): Promise<GoogleConnectResponse> {
  return bridge<GoogleConnectResponse>("google_connect");
}

export function finishGoogleConnect(state: string): Promise<GoogleConnectorStatus> {
  return bridge<GoogleConnectorStatus>("google_finish", { state });
}

export function disconnectGoogle(): Promise<GoogleConnectorStatus> {
  return bridge<GoogleConnectorStatus>("google_disconnect");
}

export function getSettings(): Promise<AgentSettings> {
  return bridge<AgentSettings>("get_settings");
}

/** Stores the gateway key in the OS credential store; never persisted by the UI. */
export function setKiloKey(key: string): Promise<AgentSettings> {
  return bridge<AgentSettings>("set_kilo_key", { key });
}

export function getPairCode(): Promise<{ code: string; expiresAt: number }> {
  return bridge<{ code: string; expiresAt: number }>("get_pair_code");
}

export function listMobileDevices(): Promise<MobileDeviceSummary[]> {
  return bridge<MobileDeviceSummary[]>("list_mobile_devices");
}

export function listAutomations(): Promise<AutomationRecord[]> {
  return bridge<AutomationRecord[]>("list_automations");
}

export function createAutomation(input: {
  name: string;
  triggerKind: string;
  triggerValue: string;
  actionKind: string;
  actionValue: string;
}): Promise<AutomationRecord> {
  return bridge<AutomationRecord>("create_automation", input);
}

export function updateAutomation(
  automationId: string,
  change: { enabled?: boolean; status?: string },
): Promise<AutomationRecord> {
  return bridge<AutomationRecord>("update_automation", {
    automationId,
    ...change,
  });
}

export function deleteAutomation(automationId: string): Promise<void> {
  return bridge<void>("delete_automation", { automationId });
}

export function runAutomation(automationId: string): Promise<string> {
  return bridge<string>("run_automation", { automationId });
}

export function listAutomationRuns(): Promise<AutomationRunRecord[]> {
  return bridge<AutomationRunRecord[]>("list_automation_runs");
}

export function listNotifications(): Promise<NotificationRecord[]> {
  return bridge<NotificationRecord[]>("list_notifications");
}

export function deleteNotification(notificationId: string): Promise<void> {
  return bridge<void>("delete_notification", { notificationId });
}

export function listCalendarEvents(): Promise<CalendarEventRecord[]> {
  return bridge<CalendarEventRecord[]>("list_calendar_events");
}

export function getCalendarMode(): Promise<CalendarMode> {
  return bridge<string>("get_calendar_mode").then(
    (mode) => mode as CalendarMode,
  );
}

export function setCalendarMode(mode: CalendarMode): Promise<CalendarMode> {
  return bridge<string>("set_calendar_mode", { mode }).then(
    (result) => result as CalendarMode,
  );
}

export function listMcpServers(): Promise<MCPServerSummary[]> {
  return bridge<MCPServerSummary[]>("list_mcp_servers");
}

export function addMcpServer(
  name: string,
  command: string,
  args: string[],
  options: {
    transport?: "stdio" | "http" | "sse";
    url?: string;
    token?: string;
  } = {},
): Promise<MCPServerSummary> {
  return bridge<MCPServerSummary>("add_mcp_server", {
    name,
    command,
    args: JSON.stringify(args),
    transport: options.transport ?? "stdio",
    url: options.url ?? null,
    token: options.token ?? null,
  });
}

export function removeMcpServer(serverId: string): Promise<void> {
  return bridge<void>("remove_mcp_server", { serverId });
}

export function testMcpServer(serverId: string): Promise<MCPServerSummary> {
  return bridge<MCPServerSummary>("test_mcp_server", { serverId });
}

export function reconnectMcpServer(serverId: string): Promise<MCPServerSummary> {
  return bridge<MCPServerSummary>("reconnect_mcp_server", { serverId });
}

export function disconnectMcpServer(serverId: string): Promise<void> {
  return bridge<void>("disconnect_mcp_server", { serverId });
}

export function checkMcpServer(serverId: string): Promise<MCPServerSummary> {
  return bridge<MCPServerSummary>("check_mcp_server", { serverId });
}

export function startMcpOAuth(serverId: string): Promise<MCPOAuthStart> {
  return bridge<MCPOAuthStart>("start_mcp_oauth", { serverId });
}

export function finishMcpOAuth(serverId: string): Promise<MCPOAuthFinish> {
  return bridge<MCPOAuthFinish>("finish_mcp_oauth", { serverId });
}

export function cancelMcpOAuth(serverId: string): Promise<void> {
  return bridge<void>("cancel_mcp_oauth", { serverId });
}

export function listMcpTools(): Promise<MCPToolSummary[]> {
  return bridge<MCPToolSummary[]>("list_mcp_tools");
}

export function setMcpTool(
  toolId: string,
  changes: {
    enabled?: boolean;
    permission?: "read" | "write" | "execute" | "delete" | "admin";
  },
): Promise<void> {
  return bridge<void>("set_mcp_tool", { toolId, ...changes });
}

export function getMonitoring(): Promise<MonitoringSettings> {
  return bridge<MonitoringSettings>("get_monitoring");
}

export function setMonitoring(
  metric: keyof MonitoringSettings,
  enabled: boolean,
): Promise<MonitoringSettings> {
  return bridge<MonitoringSettings>("set_monitoring", { metric, enabled });
}

export function listMemories(): Promise<MemoryRecord[]> {
  return bridge<MemoryRecord[]>("list_memories");
}

export function updateMemory(
  memoryId: string,
  content: string,
): Promise<MemoryRecord> {
  return bridge<MemoryRecord>("update_memory", { memoryId, content });
}

export function deleteMemory(memoryId: string): Promise<void> {
  return bridge<void>("delete_memory", { memoryId });
}

export function supersedeMemory(
  memoryId: string,
  content: string,
): Promise<MemoryRecord> {
  return bridge<MemoryRecord>("supersede_memory", { memoryId, content });
}

export function listMemoryProposals(): Promise<MemoryProposalRecord[]> {
  return bridge<MemoryProposalRecord[]>("list_memory_proposals");
}

export function manageSleep(): Promise<ManageSleepReport> {
  return bridge<ManageSleepReport>("manage_sleep");
}

export function approveMemoryProposal(proposalId: string): Promise<void> {
  return bridge<void>("approve_memory_proposal", { proposalId });
}

export function rejectMemoryProposal(proposalId: string): Promise<void> {
  return bridge<void>("reject_memory_proposal", { proposalId });
}

export function listTasks(): Promise<TaskSummary[]> {
  return bridge<TaskSummary[]>("list_tasks");
}

export function getTask(taskId: string): Promise<TaskDetail> {
  return bridge<TaskDetail>("get_task", { taskId });
}

export function cancelTask(taskId: string): Promise<void> {
  return bridge<void>("cancel_task", { taskId });
}

export function getConversationMessages(
  conversationId: string,
): Promise<MessageRecord[]> {
  return bridge<MessageRecord[]>("get_conversation_messages", {
    conversationId,
  });
}
