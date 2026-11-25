/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Dev-only token for browser preview without Tauri. Never used in production. */
  readonly VITE_AGENT_SESSION_TOKEN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
