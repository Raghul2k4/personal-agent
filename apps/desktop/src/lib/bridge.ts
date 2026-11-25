/**
 * All `invoke` argument keys must be camelCase (Tauri v2 maps them to the Rust
 * parameter names). Using snake_case here silently passes `None`/defaults or
 * fails with "missing required key".
 */
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type {
  ChatEvent,
  ChatRequest,
  ChatResponse,
  ConversationSummary,
  MCPServerSummary,
  MCPToolSummary,
  MemoryRecord,
  MessageRecord,
  MonitoringSettings,
  ShellStatus,
  TaskDetail,
  TaskSummary,
} from "@personal-agent/contracts";

/** Read the native shell status through Tauri IPC. */
export function getShellStatus(): Promise<ShellStatus> {
  return invoke<ShellStatus>("get_status");
}

/**
 * Send a chat turn to the local Python bridge through the native process.
 * The session token never enters the webview; the Rust command supplies it.
 */
export function sendMessage(request: ChatRequest): Promise<ChatResponse> {
  return invoke<ChatResponse>("send_message", {
    message: request.message,
    conversationId: request.conversationId ?? null,
  });
}

/** Subscribe to streamed chat events forwarded by the native shell. */
export async function subscribeChatEvents(
  onEvent: (event: ChatEvent) => void,
): Promise<() => void> {
  return listen<string>("chat-event", (received) => {
    try {
      onEvent(JSON.parse(received.payload) as ChatEvent);
    } catch {
      console.warn("ignoring malformed chat event", received.payload);
    }
  });
}

/** List persisted conversations, most recently updated first. */
export function listConversations(): Promise<ConversationSummary[]> {
  return invoke<ConversationSummary[]>("list_conversations");
}

/** Approve or deny a pending tool request. */
export function decideApproval(
  approvalId: string,
  approved: boolean,
  remember: boolean,
): Promise<void> {
  return invoke<void>("decide_approval", {
    approvalId,
    approved,
    remember,
  });
}

/** List configured MCP servers. */
export function listMcpServers(): Promise<MCPServerSummary[]> {
  return invoke<MCPServerSummary[]>("list_mcp_servers");
}

/** Add an MCP server by command and arguments. */
export function addMcpServer(
  name: string,
  command: string,
  args: string[],
): Promise<MCPServerSummary> {
  return invoke<MCPServerSummary>("add_mcp_server", {
    name,
    command,
    args: JSON.stringify(args),
  });
}

/** Remove an MCP server and its discovered tools. */
export function removeMcpServer(serverId: string): Promise<void> {
  return invoke<void>("remove_mcp_server", { serverId });
}

/** Connect to a server and refresh its tool list. */
export function testMcpServer(serverId: string): Promise<MCPServerSummary> {
  return invoke<MCPServerSummary>("test_mcp_server", { serverId });
}

/** List discovered MCP tools. */
export function listMcpTools(): Promise<MCPToolSummary[]> {
  return invoke<MCPToolSummary[]>("list_mcp_tools");
}

/** Enable or disable a discovered tool. */
export function setMcpTool(toolId: string, enabled: boolean): Promise<void> {
  return invoke<void>("set_mcp_tool", { toolId, enabled });
}

/** Read the current monitoring permissions. */
export function getMonitoring(): Promise<MonitoringSettings> {
  return invoke<MonitoringSettings>("get_monitoring");
}

/** Enable or disable one system metric. */
export function setMonitoring(
  metric: keyof MonitoringSettings,
  enabled: boolean,
): Promise<MonitoringSettings> {
  return invoke<MonitoringSettings>("set_monitoring", { metric, enabled });
}

/** List structured memories. */
export function listMemories(): Promise<MemoryRecord[]> {
  return invoke<MemoryRecord[]>("list_memories");
}

/** Edit a memory's content (its embedding is regenerated server-side). */
export function updateMemory(
  memoryId: string,
  content: string,
): Promise<MemoryRecord> {
  return invoke<MemoryRecord>("update_memory", {
    memoryId,
    content,
  });
}

/** Delete a memory and its embedding. */
export function deleteMemory(memoryId: string): Promise<void> {
  return invoke<void>("delete_memory", { memoryId });
}

/** List tasks for the Activity Center. */
export function listTasks(): Promise<TaskSummary[]> {
  return invoke<TaskSummary[]>("list_tasks");
}

/** Load one task with its execution steps. */
export function getTask(taskId: string): Promise<TaskDetail> {
  return invoke<TaskDetail>("get_task", { taskId });
}

/** Ask the agent to cancel a running task. */
export function cancelTask(taskId: string): Promise<void> {
  return invoke<void>("cancel_task", { taskId });
}

/** Load the raw message history of one conversation. */
export function getConversationMessages(
  conversationId: string,
): Promise<MessageRecord[]> {
  return invoke<MessageRecord[]>("get_conversation_messages", {
    conversationId,
  });
}
