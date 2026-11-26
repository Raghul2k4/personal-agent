import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  BrainCircuit,
  CalendarDays,
  Link2,
  MonitorCog,
  PanelLeftClose,
  PanelLeftOpen,
  PlugZap,
  Settings2,
  Smartphone,
  Sparkles,
  Workflow,
  X,
  type LucideIcon,
} from "lucide-react";
import type {
  ConversationSummary,
  MessageRecord,
  ShellStatus,
} from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CompanionMark } from "@/components/CompanionMark";
import { ActivityCenter } from "@/features/activity/ActivityCenter";
import { ConnectorsPanel } from "@/features/connectors/ConnectorsPanel";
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
import { useUI, type Mode, type Panel } from "@/store/ui";

const PANELS: { id: Panel; label: string; icon: LucideIcon; hint: string }[] = [
  { id: "activity", label: "Activity", icon: Activity, hint: "Live execution" },
  { id: "connectors", label: "Connectors", icon: Link2, hint: "Google & accounts" },
  { id: "memory", label: "Memory", icon: BrainCircuit, hint: "What it remembers" },
  { id: "system", label: "System", icon: MonitorCog, hint: "This machine" },
  { id: "mcp", label: "MCP", icon: PlugZap, hint: "Connected tools" },
  { id: "calendar", label: "Calendar", icon: CalendarDays, hint: "Time & plans" },
  { id: "automations", label: "Automations", icon: Workflow, hint: "Recurring work" },
  { id: "mobile", label: "Mobile", icon: Smartphone, hint: "Paired devices" },
  { id: "settings", label: "Settings", icon: Settings2, hint: "Configuration" },
];

export default function App() {
  const { mode, panel, historyOpen, setMode, setPanel, toggleHistory } = useUI();
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | undefined>();
  const [messages, setMessages] = useState<MessageRecord[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);

  useEffect(() => {
    const refresh = () => {
      getShellStatus()
        .then((value) => {
          setStatus(value);
          setStatusError(null);
        })
        .catch((cause: unknown) => setStatusError(String(cause)));
    };
    refresh();
    const timer = window.setInterval(refresh, 2000);
    return () => window.clearInterval(timer);
  }, []);

  async function refreshConversations(): Promise<ConversationSummary[]> {
    const list = await listConversations();
    setConversations(list);
    setHistoryError(null);
    return list;
  }

  async function selectConversation(id: string) {
    setActiveId(id);
    setHistoryError(null);
    try {
      setMessages(await getConversationMessages(id));
    } catch (cause) {
      setHistoryError(String(cause));
    }
  }

  useEffect(() => {
    refreshConversations()
      .then((list) => {
        if (list.length > 0) void selectConversation(list[0].id);
      })
      .catch((cause: unknown) => setHistoryError(String(cause)));
  }, []);

  async function handleTurnComplete(conversationId: string) {
    try {
      await refreshConversations();
      await selectConversation(conversationId);
    } catch (cause) {
      setHistoryError(String(cause));
    }
  }

  const activePanel = PANELS.find((entry) => entry.id === panel);
  const connected = status?.bridge === "connected";

  return (
    <div className="app-canvas flex h-screen min-w-0 flex-col overflow-hidden text-soft">
      <header className="flex h-14 shrink-0 items-center gap-4 border-b border-line/70 px-4">
        <div className="flex items-center gap-2.5">
          <CompanionMark size={28} active={connected} />
          <div className="leading-tight">
            <h1 className="brand-text text-[15px] font-semibold tracking-wide">
              Companion
            </h1>
            <p className="text-[10px] tracking-[0.18em] text-muted uppercase">
              Personal operator
            </p>
          </div>
        </div>

        <div
          className="flex items-center gap-0.5 rounded-lg border border-line bg-black/20 p-0.5"
          role="group"
          aria-label="Operating mode"
        >
          {(["companion", "operator"] as const).map((option: Mode) => (
            <button
              key={option}
              type="button"
              aria-pressed={mode === option}
              onClick={() => setMode(option)}
              className={`relative rounded-md px-3 py-1 text-[11px] font-medium capitalize transition-colors ${
                mode === option ? "text-white" : "text-muted hover:text-soft"
              }`}
            >
              {mode === option && (
                <motion.span
                  layoutId="mode-pill"
                  className="absolute inset-0 rounded-md bg-accent/20 ring-1 ring-accent/30"
                  transition={{ type: "spring", stiffness: 420, damping: 32 }}
                />
              )}
              <span className="relative z-10">{option}</span>
            </button>
          ))}
        </div>

        <div className="ml-auto flex items-center gap-2">
          <Badge tone={connected ? "success" : "warning"}>
            <span
              className={`status-dot h-1.5 w-1.5 rounded-full ${
                connected ? "bg-success text-success" : "bg-warning text-warning"
              }`}
            />
            {connected ? "Bridge online" : (statusError ?? "Bridge offline")}
          </Badge>
          {status && (
            <span className="hidden text-[10px] text-muted/70 sm:inline">
              native v{status.version}
            </span>
          )}
          <Button
            variant="ghost"
            size="icon"
            onClick={toggleHistory}
            aria-label={historyOpen ? "Hide conversations" : "Show conversations"}
            title={historyOpen ? "Hide conversations" : "Show conversations"}
          >
            {historyOpen ? <PanelLeftClose size={16} /> : <PanelLeftOpen size={16} />}
          </Button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 gap-2 p-2 pt-0">
        <nav
          aria-label="Workspaces"
          className="card glass flex w-12 shrink-0 flex-col items-center gap-1 py-2"
        >
          {PANELS.map(({ id, label, icon: Icon }) => {
            const active = panel === id;
            return (
              <button
                key={id}
                type="button"
                aria-label={label}
                aria-pressed={active}
                title={label}
                onClick={() => setPanel(id)}
                className={`relative grid h-9 w-9 place-items-center rounded-lg transition-colors ${
                  active ? "text-white" : "text-muted hover:bg-white/5 hover:text-soft"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="panel-active"
                    className="absolute inset-0 rounded-lg border border-accent/30 bg-accent/15"
                    transition={{ type: "spring", stiffness: 420, damping: 34 }}
                  />
                )}
                <Icon size={16} className="relative z-10" />
              </button>
            );
          })}
          <div className="mt-auto px-2 text-center text-[9px] leading-tight text-muted/40">
            v0.1
          </div>
        </nav>

        <AnimatePresence initial={false}>
          {historyOpen && (
            <motion.aside
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 216, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: "spring", stiffness: 380, damping: 36 }}
              className="card glass flex min-w-0 shrink-0 flex-col overflow-hidden"
            >
              <div className="border-b border-line/60 p-2.5">
                <Button
                  variant="subtle"
                  size="sm"
                  className="w-full justify-start"
                  onClick={() => {
                    setActiveId(undefined);
                    setMessages([]);
                    setHistoryError(null);
                  }}
                >
                  <Sparkles size={13} /> New conversation
                </Button>
              </div>
              <nav
                aria-label="Conversation history"
                className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2"
              >
                {conversations.length === 0 && (
                  <p className="px-2 py-6 text-center text-[11px] text-muted/60">
                    Your conversations will appear here.
                  </p>
                )}
                {conversations.map((conversation) => (
                  <button
                    key={conversation.id}
                    type="button"
                    onClick={() => void selectConversation(conversation.id)}
                    className={`group flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[11px] transition-colors ${
                      conversation.id === activeId
                        ? "bg-accent/12 text-white ring-1 ring-accent/20"
                        : "text-muted hover:bg-white/5 hover:text-soft"
                    }`}
                  >
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent/40 group-hover:bg-accent" />
                    <span className="truncate">{conversation.title}</span>
                  </button>
                ))}
              </nav>
              {historyError && (
                <p role="alert" className="border-t border-line/60 p-2 text-[10px] text-danger">
                  {historyError}
                </p>
              )}
            </motion.aside>
          )}
        </AnimatePresence>

        <section className="card glass flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          <ChatPanel
            key={activeId ?? "new"}
            conversationId={activeId}
            initialMessages={messages}
            onTurnComplete={handleTurnComplete}
          />
        </section>

        <AnimatePresence initial={false}>
          {activePanel && (
            <motion.aside
              key={activePanel.id}
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 324, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: "spring", stiffness: 380, damping: 36 }}
              className="card glass flex min-w-0 shrink-0 flex-col overflow-hidden"
            >
              <div className="flex shrink-0 items-center gap-2 border-b border-line/60 px-3 py-3">
                <activePanel.icon size={15} className="text-accent" />
                <div className="min-w-0 flex-1 leading-tight">
                  <h2 className="text-xs font-semibold text-white">{activePanel.label}</h2>
                  <p className="truncate text-[10px] text-muted">{activePanel.hint}</p>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7"
                  onClick={() => setPanel(null)}
                  aria-label="Close panel"
                >
                  <X size={14} />
                </Button>
              </div>
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                {activePanel.id === "activity" ? (
                  <ActivityCenter />
                ) : activePanel.id === "connectors" ? (
                  <ConnectorsPanel />
                ) : activePanel.id === "memory" ? (
                  <MemoryPanel />
                ) : activePanel.id === "system" ? (
                  <SystemPanel />
                ) : activePanel.id === "mcp" ? (
                  <McpPanel />
                ) : activePanel.id === "calendar" ? (
                  <CalendarPanel />
                ) : activePanel.id === "automations" ? (
                  <AutomationPanel />
                ) : activePanel.id === "mobile" ? (
                  <MobilePanel />
                ) : (
                  <SettingsPanel />
                )}
              </div>
            </motion.aside>
          )}
        </AnimatePresence>
      </div>

    </div>
  );
}
