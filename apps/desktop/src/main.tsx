import React from "react";
import ReactDOM from "react-dom/client";
import { getCurrentWindow } from "@tauri-apps/api/window";
import "@fontsource-variable/inter";
import App from "./App";
import { CompanionPresence } from "./features/companion/CompanionPresence";
import { OverlayApp } from "./overlay/OverlayApp";
import "./index.css";

const windowLabel =
  "__TAURI_INTERNALS__" in window ? getCurrentWindow().label : "";
const isOverlay = windowLabel === "overlay";
const isCompanion = windowLabel === "companion";

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    {isCompanion ? (
      <CompanionPresence />
    ) : isOverlay ? (
      <OverlayApp />
    ) : (
      <App />
    )}
  </React.StrictMode>,
);
