import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type {
  ChatEvent,
  ChatRequest,
  ChatResponse,
  ConversationSummary,
  MessageRecord,
  ShellStatus,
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
    conversation_id: request.conversationId ?? null,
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
    approval_id: approvalId,
    approved,
    remember,
  });
}

/** Load the raw message history of one conversation. */
export function getConversationMessages(
  conversationId: string,
): Promise<MessageRecord[]> {
  return invoke<MessageRecord[]>("get_conversation_messages", {
    conversation_id: conversationId,
  });
}
