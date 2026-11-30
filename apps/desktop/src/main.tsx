import React from "react";
import ReactDOM from "react-dom/client";
import { getCurrentWindow } from "@tauri-apps/api/window";
import "@fontsource-variable/inter";
import App from "./App";
import { CompanionPresence } from "./features/companion/CompanionPresence";
import { CompanionPreview } from "./features/companion/CompanionPreview";
import { PRESETS, type Mood } from "./features/companion/presets";
import { OverlayApp } from "./overlay/OverlayApp";
import "./index.css";

const windowLabel =
  "__TAURI_INTERNALS__" in window ? getCurrentWindow().label : "";
const isOverlay = windowLabel === "overlay";
const isCompanion = windowLabel === "companion";

// Dev-only harness: /?preset=cat&bubble=approval&mood=done
const params = import.meta.env.DEV ? new URLSearchParams(window.location.search) : null;
const requestedPreset = params?.get("preset") ?? null;
const previewPreset = PRESETS.find((item) => item.id === requestedPreset)?.id;
const previewBubble = params?.get("bubble") ?? "text";
const previewMood = (params?.get("mood") ?? "idle") as Mood;

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    {isCompanion ? (
      <CompanionPresence />
    ) : previewPreset ? (
      <CompanionPreview
        preset={previewPreset}
        bubble={
          previewBubble === "approval" || previewBubble === "question"
            ? previewBubble
            : "text"
        }
        mood={previewMood}
      />
    ) : isOverlay ? (
      <OverlayApp />
    ) : (
      <App />
    )}
  </React.StrictMode>,
);
