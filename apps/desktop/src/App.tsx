import { useCallback, useEffect, useState } from "react";
import type {
  ConversationSummary,
  MessageRecord,
  ShellStatus,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { ActivityCenter } from "@/features/activity/ActivityCenter";
import { AutomationPanel } from "@/features/automation/AutomationPanel";
import { CalendarPanel } from "@/features/calendar/CalendarPanel";
import { ChatPanel } from "@/features/chat/ChatPanel";
import { McpPanel } from "@/features/mcp/McpPanel";
import { MemoryPanel } from "@/features/memory/MemoryPanel";
import { MobilePanel } from "@/features/mobile/MobilePanel";
import { SettingsPanel } from "@/features/settings/SettingsPanel";
import { SystemPanel } from "@/features/system/SystemPanel";
import {
  getConversationMessages,
  getShellStatus,
  listConversations,
} from "@/lib/bridge";

type Mode = "companion" | "operator";

function initialMode(): Mode {
  try {
    return localStorage.getItem("personal-agent-mode") === "operator"
      ? "operator"
      : "companion";
  } catch {
    return "companion";
  }
}

export default function App() {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [sideTab, setSideTab] = useState<
    | "activity"
    | "memory"
    | "system"
    | "mcp"
    | "calendar"
    | "automations"
    | "mobile"
    | "settings"
  >("activity");
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | undefined>();
  const [messages, setMessages] = useState<MessageRecord[]>([]);
  // Conversation history is loaded from the native bridge on startup.
  const [historyError, setHistoryError] = useState<string | null>(null);

  useEffect(() => {
    const refreshStatus = () => {
      getShellStatus()
        .then((value) => {
          setStatus(value);
          setStatusError(null);
        })
        .catch((cause: unknown) => setStatusError(String(cause)));
    };
    refreshStatus();
    const timer = window.setInterval(refreshStatus, 2000);
    return () => window.clearInterval(timer);
  }, []);

  const refreshConversations = useCallback(async () => {
    const list = await listConversations();
    setConversations(list);
    return list;
  }, []);

  const selectConversation = useCallback(async (id: string) => {
    setActiveId(id);
    setHistoryError(null);
    try {
      setMessages(await getConversationMessages(id));
    } catch (cause) {
      setHistoryError(String(cause));
    }
  }, []);

  useEffect(() => {
    refreshConversations()
      .then((list) => {
        if (list.length > 0) void selectConversation(list[0].id);
      })
      .catch((cause: unknown) => setHistoryError(String(cause)));
  }, [refreshConversations, selectConversation]);

  async function handleTurnComplete(conversationId: string) {
    try {
      await refreshConversations();
      await selectConversation(conversationId);
    } catch (cause) {
      setHistoryError(String(cause));
    }
  }

  function switchMode(next: Mode) {
    setMode(next);
    try {
      localStorage.setItem("personal-agent-mode", next);
    } catch {
      // Mode is a UI preference; failure to persist is not fatal.
    }
  }

  function startNewChat() {
    setActiveId(undefined);
    setMessages([]);
    setHistoryError(null);
  }

  return (
    <main className="flex h-screen min-w-0 flex-col overflow-hidden">
      <header className="flex items-center justify-between border-b border-white/10 px-6 py-3">
        <div className="flex items-center gap-3">
          <h1 className="text-sm font-semibold tracking-wide">Companion</h1>
          <div className="flex gap-1" role="group" aria-label="Operating mode">
            {(["companion", "operator"] as const).map((option) => (
              <button
                key={option}
                type="button"
                aria-pressed={mode === option}
                onClick={() => switchMode(option)}
                className={`rounded-md px-2 py-1 text-[11px] capitalize ${
                  mode === option
                    ? "bg-accent/20 text-white"
                    : "text-white/40 hover:text-white"
                }`}
              >
                {option}
              </button>
            ))}
          </div>
        </div>
        <p className="text-xs text-white/40" data-testid="shell-status">
          {status
            ? `native v${status.version} · bridge: ${status.bridge}`
            : (statusError ?? "starting…")}
        </p>
      </header>

      <div className="flex min-h-0 flex-1">
        <aside className="flex w-52 shrink-0 flex-col gap-2 border-r border-white/10 p-3">
          <Button variant="outline" size="sm" onClick={startNewChat}>
            New chat
          </Button>
          <nav aria-label="Conversation history" className="min-h-0 flex-1 space-y-1 overflow-y-auto">
            {conversations.map((conversation) => (
              <button
                key={conversation.id}
                type="button"
                onClick={() => void selectConversation(conversation.id)}
                className={`w-full truncate rounded-md px-2 py-1.5 text-left text-xs ${
                  conversation.id === activeId
                    ? "bg-accent/20 text-white"
                    : "text-white/50 hover:bg-white/5 hover:text-white"
                }`}
              >
                {conversation.title}
              </button>
            ))}
          </nav>
          {historyError && (
            <p role="alert" className="text-xs text-red-300">
              {historyError}
            </p>
          )}
        </aside>

        <ChatPanel
          key={activeId ?? "new"}
          conversationId={activeId}
          initialMessages={messages}
          onTurnComplete={handleTurnComplete}
        />
        <aside className="flex w-80 shrink-0 flex-col overflow-hidden border-l border-white/10">
          <div
            className="grid shrink-0 grid-cols-4 gap-1 border-b border-white/10 p-2"
            role="tablist"
            aria-label="Side panel"
          >
            {(
              [
                "activity",
                "memory",
                "system",
                "mcp",
                "calendar",
                "automations",
                "mobile",
                "settings",
              ] as const
            ).map((tab) => (
              <button
                key={tab}
                type="button"
                role="tab"
                aria-selected={sideTab === tab}
                onClick={() => setSideTab(tab)}
                className={`truncate rounded-md px-1.5 py-1 text-[11px] capitalize ${
                  sideTab === tab
                    ? "bg-accent/20 text-white"
                    : "text-white/40 hover:text-white"
                }`}
                title={tab}
              >
                {tab === "mcp" ? "MCP" : tab}
              </button>
            ))}
          </div>
          {sideTab === "activity" ? (
            <ActivityCenter />
          ) : sideTab === "memory" ? (
            <MemoryPanel />
          ) : sideTab === "system" ? (
            <SystemPanel />
          ) : sideTab === "mcp" ? (
            <McpPanel />
          ) : sideTab === "calendar" ? (
            <CalendarPanel />
          ) : sideTab === "automations" ? (
            <AutomationPanel />
          ) : sideTab === "mobile" ? (
            <MobilePanel />
          ) : (
            <SettingsPanel />
          )}
        </aside>
      </div>
    </main>
  );
}
