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

/** Typed events emitted while a chat turn streams. */
export type ChatEvent =
  | { type: "start"; conversationId: string }
  | { type: "delta"; conversationId: string; text: string }
  | { type: "done"; conversationId: string }
  | { type: "error"; conversationId: string; message: string }
  | {
      type: "approval-request";
      conversationId: string;
      approvalId: string;
      tool: string;
      args: Record<string, unknown>;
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
    };
