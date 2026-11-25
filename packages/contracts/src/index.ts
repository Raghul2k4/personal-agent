/**
 * Shared contracts between the desktop UI and the local Python agent.
 *
 * Python mirrors these shapes with Pydantic models in `apps/agent/src/api/schemas.py`.
 * Keep this file small and dependency-free: it is consumed by both Vite and tsc.
 */

/** Status returned by the native shell while the agent bridge is not yet connected. */
export interface ShellStatus {
  version: string;
  mode: "companion" | "operator";
  bridge: "not_connected" | "connecting" | "connected" | "error";
}

// Slice 1 adds: ChatRequest, ChatResponse, ChatEvent.
