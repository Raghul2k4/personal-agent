import { create } from "zustand";

export type Mode = "companion" | "operator";
export type Panel =
  | "activity"
  | "prompt"
  | "connectors"
  | "memory"
  | "system"
  | "mcp"
  | "calendar"
  | "jobs"
  | "automations"
  | "mobile"
  | "settings";

function storedMode(): Mode {
  try {
    return localStorage.getItem("personal-agent-mode") === "operator"
      ? "operator"
      : "companion";
  } catch {
    return "companion";
  }
}

interface UIState {
  mode: Mode;
  panel: Panel | null;
  historyOpen: boolean;
  setMode: (mode: Mode) => void;
  setPanel: (panel: Panel | null) => void;
  toggleHistory: () => void;
}

export const useUI = create<UIState>((set, get) => ({
  mode: storedMode(),
  panel: null,
  historyOpen: false,
  setMode: (mode) => {
    try {
      localStorage.setItem("personal-agent-mode", mode);
    } catch {
      // UI preference only.
    }
    set({ mode });
  },
  setPanel: (panel) => set({ panel: get().panel === panel ? null : panel }),
  toggleHistory: () => set({ historyOpen: !get().historyOpen }),
}));
