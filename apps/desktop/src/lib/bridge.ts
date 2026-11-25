import { invoke } from "@tauri-apps/api/core";
import type { ChatRequest, ChatResponse, ShellStatus } from "@personal-agent/contracts";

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
