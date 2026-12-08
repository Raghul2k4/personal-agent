/**
 * Shared contracts between the desktop UI and the local Python agent.
 *
 * Python mirrors these shapes with Pydantic models in
 * `apps/agent/src/personal_agent/api/schemas.py`.
 * Keep this file small and dependency-free: it is consumed by both Vite and tsc.
 */

/** Status returned by the native shell while the agent bridge is not yet connected. */
export interface ShellStatus {
  version: string;
  mode: "companion" | "operator";
  bridge: "not_connected" | "connecting" | "connected" | "error";
}

/** Input to a chat turn. Mirrored by `ChatRequest` in Python. */
export interface ChatRequest {
  message: string;
  /** Omit for a new conversation; reuse to continue one. */
  conversationId?: string;
  /** Run through the seamless, verified step loop. */
  seamless?: boolean;
  /** One screenshot up front, one verification at the end (less latency). */
  fast?: boolean;
  /** Optional validated plan titles for the run. */
  planSteps?: string[];
  /** Resume a checkpointed task instead of starting a new one. */
  resumeTaskId?: string;
}

/** Output of a chat turn. Mirrored by `ChatResponse` in Python. */
export interface ChatResponse {
  reply: string;
  conversationId: string;
}

/** A conversation shown in the history sidebar. */
export interface ConversationSummary {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
}

/** A persisted raw chat message. This is history, not memory. */
export interface MessageRecord {
  id: number;
  conversationId: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
}

/** A paired mobile device. */
export interface MobileDeviceSummary {
  id: string;
  name: string;
  pairedAt: string;
  lastSeenAt: string;
}

/** A scheduled automation. */
export interface AutomationRecord {
  id: string;
  name: string;
  triggerKind: "interval" | "once" | "cron" | "file" | "app";
  triggerValue: string;
  actionKind: "notify" | "os_notify" | "prompt" | "tool";
  actionValue: string;
  enabled: boolean;
  status: string;
  nextRunAt: string | null;
  lastRunAt: string | null;
  maxRetries: number;
  createdAt: string;
}

/** One execution attempt of an automation. */
export interface AutomationRunRecord {
  id: string;
  automationId: string;
  status: string;
  attempt: number;
  result: string | null;
  error: string | null;
  startedAt: string;
  finishedAt: string | null;
}

/** A deduplicated notification. */
export interface NotificationRecord {
  id: string;
  kind: string;
  title: string;
  body: string;
  dedupeKey: string;
  createdAt: string;
}

/** A calendar event shown in the Calendar panel. */
export interface CalendarEventRecord {
  id: string;
  title: string;
  startAt: string;
  endAt: string;
  source: string;
  createdAt: string;
}

export type CalendarMode = "read-only" | "suggest";

/** A configured MCP server and its last known connection status. */
export interface MCPServerSummary {
  id: string;
  name: string;
  command: string;
  args: string[];
  cwd: string | null;
  status: string;
  lastError: string | null;
  createdAt: string;
  transport: "stdio" | "http" | "sse";
  url: string | null;
  hasToken: boolean;
  lastConnectedAt: string | null;
  toolCount: number;
  authMode: "bearer" | "oauth";
}

/** OAuth PKCE flow started for an MCP server. */
export interface MCPOAuthStart {
  authorizationUrl: string;
  state: string;
  redirectUri: string;
}

export interface MCPOAuthFinish {
  expiresIn: number | null;
  scope: string | null;
  hasRefreshToken: boolean;
}

/** A tool discovered from an MCP server. */
export interface MCPToolSummary {
  id: string;
  serverId: string;
  name: string;
  externalName: string;
  description: string;
  enabled: boolean;
  permission: "read" | "write" | "execute" | "delete" | "admin";
}

/** Which system metrics the agent is allowed to collect. */
export interface MonitoringSettings {
  cpu: boolean;
  memory: boolean;
  disk: boolean;
  battery: boolean;
  network: boolean;
}

/** Non-secret runtime configuration. The API key is never included. */
export interface AgentSettings {
  model: string;
  provider: string;
  baseUrl: string;
  hasApiKey: boolean;
}

/** User-controlled companion behaviour. */
export interface Personality {
  name: string;
  tone: string;
  verbosity: string;
  boundaries: string;
  instructions: string;
}

/** Offline voice capability report. */
export interface VoiceStatus {
  sttAvailable: boolean;
  ttsEngine: string;
}

/** Local Ollama / LM Studio configuration. */
export interface LocalModelSettings {
  enabled: boolean;
  mode: "cloud" | "local" | "hybrid";
  workloads: Record<"conversation" | "planning" | "coding" | "vision", "local" | "cloud">;
  baseUrl: string;
  conversation: string;
  planning: string;
  coding: string;
  vision: string;
  stt: string;
  tts: string;
}

/** A model offered by the local model library. */
export interface ModelCatalogItem {
  name: string;
  label: string;
  kind: "chat" | "coding" | "vision" | "stt" | "tts";
  sizeB: number;
  mobileOk: boolean;
  description: string;
  ollama: boolean;
  installed: boolean;
}

export interface ModelActionResult {
  ok: boolean;
  message: string;
}

export interface ModelPullJob {
  ok: boolean;
  jobId?: string;
  message: string;
}

export interface ModelPullStatus {
  ok: boolean;
  state: "running" | "queued" | "done" | "error";
  name?: string;
  status?: string;
  percent?: number;
  completed?: number;
  total?: number;
  rateBps?: number;
  position?: number;
  message: string;
}

/** Best-effort snapshot of what is on screen for the overlay. */
export interface DesktopContext {
  windowTitle: string;
  clipboardText: string;
  selectedText: string;
}

/** Filesystem boundaries for file tools. */
export interface RootsSettings {
  allowedRoots: string[];
  excludedPaths: string[];
}

/** A user rule that tightens or relaxes a tool action before approval. */
export interface AutonomyRule {
  id: string;
  tool: string;
  actionClass: string;
  effect: "ask" | "deny" | "allow";
  note: string;
}

export interface AgentControlRecord {
  paused: boolean;
  reason: string;
  updatedAt?: string;
}

/** One optional clarifying question about a rough prompt. */
export interface ClarifyingQuestion {
  id: string;
  question: string;
  why: string;
  /** Suggestions, never facts about the user. Always optional. */
  suggestedAnswers: string[];
  allowFreeform: boolean;
  skippable: boolean;
}

export interface ClarifyResult {
  questions: ClarifyingQuestion[];
  notes: string;
  /** True when the model could not be used; nothing was invented. */
  honestFallback: boolean;
}

export interface AnsweredQuestion {
  questionId: string;
  question: string;
  answer: string;
}

/** A faithful, more detailed rewrite of the user's rough prompt. */
export interface ImprovedPrompt {
  original: string;
  improvedPrompt: string;
  assumptions: string[];
  openQuestions: string[];
  changes: string[];
  preserved: string[];
  answered: AnsweredQuestion[];
  /** True when the original was returned unchanged. */
  honestFallback: boolean;
}

export interface AuditVerifyRecord {
  ok: boolean;
  checked: number;
  brokenId?: number | null;
  legacy: number;
  message: string;
}

/** Boundaries the scheduler respects. */
export interface CompanionSettings {
  checkinsEnabled: boolean;
  checkinMinutes: number;
  checkinPrompt: string;
  proactiveNotifications: boolean;
  presenceEnabled: boolean;
  sass: "off" | "playful" | "spicy";
  presencePreset: "blob" | "cat" | "ghost" | "robot";
}

export interface SchedulingSettings {
  mode: "suggest" | "controlled" | "read_only";
  workStart: string;
  workEnd: string;
  maxDailyHours: number;
  protectedBlocks: string;
  allowMovingMeetings: boolean;
}

/** Per-workload model selection. */
export interface ModelRouting {
  conversation: string;
  planning: string;
  coding: string;
  vision: string;
  allowPaid: boolean;
  /** off | low | medium | high — cloud models only. */
  reasoningEffort: "off" | "low" | "medium" | "high";
  /** Workloads that request reasoning: conversation, planning, coding. */
  reasoningWorkloads: string[];
}

/** One persisted step of a durable job. */
export interface JobStep {
  title: string;
  status: string;
  detail: string;
}

/** A durable, resumable long-running job (Cowork-lite Job Runner). */
export interface Job {
  id: string;
  goal: string;
  workspace: string;
  status: string;
  template: string;
  steps: JobStep[];
  maxSteps: number;
  deadlineMinutes: number;
  detail: string;
  reportPath: string | null;
  createdAt: string;
  updatedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
}

/** A named job template (morning briefing, inbox triage, evening review). */
export interface JobTemplate {
  name: string;
  label: string;
  goal: string;
}

/** A model offered by the gateway. */
export interface AvailableModel {
  id: string;
  name: string;
  free: boolean;
}

/** What the model currently sees for a conversation. */
export interface ConversationContext {
  approxTokens: number;
  messageCount: number;
  hasSummary: boolean;
  summary: string;
}

/** Non-secret state of the Google connector. */
export interface GoogleConnectorStatus {
  connected: boolean;
  clientIdConfigured: boolean;
  clientSecretConfigured: boolean;
  email: string;
  scopes: string[];
  expiresAt: number | null;
}

/** Loopback OAuth flow hand-off. */
export interface GoogleConnectResponse {
  state: string;
  authUrl: string;
}

/** Structured memory metadata. Embeddings never leave the runtime. */
export interface MemoryRecord {
  id: string;
  category: string;
  content: string;
  source: string;
  createdAt: string;
  updatedAt: string;
}

/** A Manage-layer change waiting for human approval. */
export interface MemoryProposalRecord {
  id: string;
  kind: "consolidate" | "expire";
  keepId: string;
  duplicateIds: string[];
  reason: string;
  createdAt: string;
}

/** What an unattended Manage pass did; it never invalidates truth. */
export interface ManageSleepReport {
  weightsSettled: number;
  consolidationProposals: number;
  expiryProposals: number;
}

export type TaskStatus =
  | "pending"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

/** A task shown in the Activity Center. */
export interface TaskSummary {
  id: string;
  description: string;
  status: TaskStatus;
  mode: "companion" | "operator";
  createdAt: string;
  updatedAt: string;
  result: string | null;
}

/** One execution step of a task. */
export interface TaskStepRecord {
  id: number;
  taskId: string;
  title: string;
  status: TaskStatus;
  detail: string | null;
  createdAt: string;
  updatedAt: string;
}

/** A task with its ordered steps. */
export interface TaskDetail extends TaskSummary {
  steps: TaskStepRecord[];
}

/** Typed events emitted while a chat turn streams. */
export type ChatEvent =
  | { type: "start"; conversationId: string }
  | {
      type: "runtime-selected";
      conversationId: string;
      runtime: "local" | "cloud";
      workload: string;
    }
  | {
      type: "runtime-fallback";
      conversationId: string;
      from: "local" | "cloud";
      to: "local" | "cloud";
      reason: string;
    }
  | { type: "delta"; conversationId: string; text: string }
  | {
      /** Internal reasoning streamed by a reasoning model. Live-only. */
      type: "reasoning";
      conversationId: string;
      text: string;
    }
  | { type: "done"; conversationId: string }
  | { type: "error"; conversationId: string; message: string }
  | {
      type: "approval-request";
      conversationId: string;
      approvalId: string;
      tool: string;
      args: Record<string, unknown>;
      reason: string;
    }
  | {
      type: "approval-resolved";
      conversationId: string;
      approvalId: string;
      approved: boolean;
    }
  | {
      type: "tool-result";
      conversationId: string;
      tool: string;
      ok: boolean;
      message: string;
      args: Record<string, unknown>;
      risk: string;
      durationMs: number;
    }
  | { type: "task-started"; taskId: string; description: string }
  | {
      type: "task-step";
      taskId: string;
      stepId: number;
      title: string;
      status: TaskStatus;
      detail: string | null;
    }
  | { type: "task-finished"; taskId: string; status: TaskStatus }
  | { type: "task-cancelled"; taskId: string }
  | {
      type: "memory-saved";
      memoryId: string;
      category: string;
      content: string;
    };
