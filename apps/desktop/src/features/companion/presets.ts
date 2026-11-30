import type { CompanionSettings } from "@personal-agent/contracts";

export type PresetId = CompanionSettings["presencePreset"];

export type Mood =
  | "idle"
  | "thinking"
  | "working"
  | "verifying"
  | "approval"
  | "done"
  | "error"
  | "talking";

/** Cycle order for the Alt+Shift+O hotkey and the Settings picker. */
export const PRESETS: ReadonlyArray<{ id: PresetId; label: string; blurb: string }> = [
  { id: "blob", label: "Blob", blurb: "Rounded square, dot eyes" },
  { id: "cat", label: "Cat", blurb: "Perky ears and whiskers" },
  { id: "ghost", label: "Ghost", blurb: "Floats with a wavy hem" },
  { id: "robot", label: "Robot", blurb: "Antenna and slot eyes" },
];
