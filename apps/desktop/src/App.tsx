import { useEffect, useMemo, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  BrainCircuit,
  CalendarDays,
  History,
  Link2,
  ListChecks,
  MessageSquare,
  MonitorCog,
  PlugZap,
  Plus,
  Search,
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
import { JobsPanel } from "@/features/jobs/JobsPanel";
import { ModelSwitcher } from "@/features/settings/ModelSwitcher";
import { ChatPanel } from "@/features/chat/ChatPanel";
import { McpPanel } from "@/features/mcp/McpPanel";
import { MemoryPanel } from "@/features/memory/MemoryPanel";
import { MobilePanel } from "@/features/mobile/MobilePanel";
import { PromptImproverPanel } from "@/features/prompt/PromptImproverPanel";
import { SettingsPanel } from "@/features/settings/SettingsPanel";
import { SystemPanel } from "@/features/system/SystemPanel";
import {
  getConversationMessages,
  getCompanion,
  getAgentControl,
  getShellStatus,
  listConversations,
  setAgentControl,
  setCompanionVisible,
} from "@/lib/bridge";
import { friendlyTitle } from "@/lib/titles";
import { useUI, type Mode, type Panel } from "@/store/ui";

interface PanelItem {
  id: Panel;
  label: string;
  icon: LucideIcon;
  hint: string;
}

const PANEL_GROUPS: { label: string; items: PanelItem[] }[] = [
  {
    label: "Workspace",
    items: [
      { id: "activity", label: "Activity", icon: Activity, hint: "What the agent is doing" },
      { id: "prompt", label: "Prompt improver", icon: Sparkles, hint: "Turn rough ideas into detail" },
      { id: "memory", label: "Memory", icon: BrainCircuit, hint: "What it remembers" },
      { id: "system", label: "System", icon: MonitorCog, hint: "This computer" },
    ],
  },
  {
    label: "Connections",
    items: [
      { id: "connectors", label: "Connectors", icon: Link2, hint: "Google and accounts" },
      { id: "mcp", label: "MCP servers", icon: PlugZap, hint: "External tools" },
      { id: "mobile", label: "Mobile", icon: Smartphone, hint: "Paired devices" },
    ],
  },
  {
    label: "Plan",
    items: [
      { id: "calendar", label: "Calendar", icon: CalendarDays, hint: "Time and plans" },
      { id: "jobs", label: "Jobs", icon: ListChecks, hint: "Long tasks, Cowork-style" },
      { id: "automations", label: "Automations", icon: Workflow, hint: "Recurring work" },
    ],
  },
  {
    label: "Preferences",
    items: [
      { id: "settings", label: "Settings", icon: Settings2, hint: "Models, voice and permissions" },
    ],
  },
];

const ALL_PANELS = PANEL_GROUPS.flatMap((group) => group.items);

function formatShortDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date();
  return date.toDateString() === today.toDateString()
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
}

export default function App() {
  const { mode, panel, historyOpen, setMode, setPanel, toggleHistory } = useUI();
  const [status, setStatus] = useState<ShellStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | undefined>();
  const [messages, setMessages] = useState<MessageRecord[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyQuery, setHistoryQuery] = useState("");
  const [paused, setPaused] = useState(false);

  async function togglePause() {
    const next = !paused;
    try {
      const control = await setAgentControl(next);
      setPaused(control.paused);
    } catch {
      // keep the last known state; the bridge error is not worth a toast here
    }
  }

  useEffect(() => {
    getAgentControl()
      .then((control) => setPaused(control.paused))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    getCompanion()
      .then((settings) => setCompanionVisible(settings.presenceEnabled))
      .catch(() => undefined);
  }, []);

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

  function startNewConversation() {
    setActiveId(undefined);
    setMessages([]);
    setHistoryError(null);
    setHistoryQuery("");
  }

  function openPanel(id: Panel) {
    // Give the conversation room: history and a workspace panel should not
    // both steal width on a typical laptop screen.
    if (panel !== id && historyOpen) toggleHistory();
    setPanel(id);
  }

  const activePanel = ALL_PANELS.find((entry) => entry.id === panel);
  const connected = status?.bridge === "connected";
  const visibleConversations = useMemo(() => {
    const query = historyQuery.trim().toLowerCase();
    const list = query
      ? conversations.filter((item) =>
          friendlyTitle(item.title).toLowerCase().includes(query),
        )
      : conversations;
    return [...list].reverse();
  }, [conversations, historyQuery]);

  return (
    <div className="app-canvas flex h-screen min-w-0 flex-col overflow-hidden text-soft">
      <header className="flex h-16 shrink-0 items-center gap-5 border-b border-line/70 px-5">
        <div className="flex items-center gap-3">
          <CompanionMark size={32} active={connected} />
          <div className="leading-tight">
            <h1 className="brand-text text-base font-semibold tracking-wide">
              Companion
            </h1>
            <p className="text-[10px] tracking-[0.18em] text-muted uppercase">
              Personal operator
            </p>
          </div>
        </div>

        <div
          className="flex items-center gap-1 rounded-lg border border-line bg-black/30 p-1"
          role="group"
          aria-label="Operating mode"
        >
          {(["companion", "operator"] as const).map((option: Mode) => (
            <button
              key={option}
              type="button"
              aria-pressed={mode === option}
              onClick={() => setMode(option)}
              className={`relative rounded-md px-3.5 py-1.5 text-xs font-medium capitalize transition-colors ${
                mode === option ? "text-white" : "text-muted hover:text-soft"
              }`}
            >
              {mode === option && (
                <motion.span
                  layoutId="mode-pill"
                  className="absolute inset-0 rounded-md bg-white/10 ring-1 ring-white/20"
                  transition={{ type: "spring", stiffness: 420, damping: 32 }}
                />
              )}
              <span className="relative z-10">{option}</span>
            </button>
          ))}
        </div>

        <div className="ml-auto flex items-center gap-2.5">
          <ModelSwitcher />
          <Button
            variant={paused ? "subtle" : "outline"}
            size="sm"
            onClick={togglePause}
            aria-pressed={paused}
            className={paused ? "text-xs ring-1 ring-white/50" : "text-xs"}
            title={
              paused
                ? "Agent is paused: no tools can run. Click to resume."
                : "Pause everything: blocks every tool and cancels work in flight."
            }
          >
            {paused ? "Paused — resume" : "Pause agent"}
          </Button>
          <Badge tone={connected ? "success" : "warning"} className="text-[11px]">
            <span
              className={`status-dot h-2 w-2 rounded-full ${
                connected ? "bg-success text-success" : "bg-warning text-warning"
              }`}
            />
            {connected ? "Bridge online" : (statusError ?? "Bridge offline")}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            onClick={startNewConversation}
            className="text-xs"
          >
            <Plus size={14} /> New chat
          </Button>
          <Button
            variant={historyOpen ? "subtle" : "ghost"}
            size="sm"
            onClick={toggleHistory}
            aria-pressed={historyOpen}
            aria-label={historyOpen ? "Hide conversation history" : "Show conversation history"}
            className="text-xs"
          >
            <History size={14} /> History
          </Button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 gap-2 p-2 pt-0">
        <nav
          aria-label="Workspaces"
          className="card glass flex w-40 shrink-0 flex-col overflow-hidden"
        >
          <div className="border-b border-line/60 p-2">
            <button
              type="button"
              onClick={() => setPanel(null)}
              aria-pressed={panel === null}
              className={`relative flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium transition-colors ${
                panel === null
                  ? "bg-white/10 text-white"
                  : "text-muted hover:bg-white/5 hover:text-soft"
              }`}
            >
              <MessageSquare size={15} />
              Conversation
            </button>
          </div>
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-2 py-3">
            {PANEL_GROUPS.map((group) => (
              <div key={group.label}>
                <p className="px-2.5 pb-1 text-[9px] font-semibold tracking-[0.14em] text-muted/45 uppercase">
                  {group.label}
                </p>
                <div className="space-y-0.5">
                  {group.items.map(({ id, label, icon: Icon }) => {
                    const active = panel === id;
                    return (
                      <button
                        key={id}
                        type="button"
                        aria-current={active ? "page" : undefined}
                        title={ALL_PANELS.find((item) => item.id === id)?.hint}
                        onClick={() => openPanel(id)}
                        className={`relative flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors ${
                          active
                            ? "bg-white/10 text-white"
                            : "text-muted hover:bg-white/5 hover:text-soft"
                        }`}
                      >
                        {active && (
                          <span className="absolute top-1/2 left-0 h-4 w-0.5 -translate-y-1/2 rounded-full bg-white" />
                        )}
                        <Icon size={15} className="shrink-0" />
                        <span className="truncate">{label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
          <div className="border-t border-line/60 px-3 py-2 text-[10px] text-muted/40">
            v0.1 · runs locally
          </div>
        </nav>

        <AnimatePresence initial={false}>
          {historyOpen && (
            <motion.aside
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 248, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: "spring", stiffness: 380, damping: 36 }}
              className="card glass flex min-w-0 shrink-0 flex-col overflow-hidden"
            >
              <div className="shrink-0 space-y-2 border-b border-line/60 p-3">
                <Button
                  variant="subtle"
                  size="sm"
                  className="w-full justify-start text-xs"
                  onClick={startNewConversation}
                >
                  <Plus size={14} /> New conversation
                </Button>
                <div className="relative">
                  <Search
                    size={13}
                    className="absolute top-1/2 left-2.5 -translate-y-1/2 text-muted"
                  />
                  <input
                    type="search"
                    aria-label="Search conversations"
                    value={historyQuery}
                    onChange={(event) => setHistoryQuery(event.target.value)}
                    placeholder="Search conversations…"
                    className="h-9 w-full rounded-lg border border-line bg-black/40 pr-2 pl-8 text-xs text-soft outline-none placeholder:text-muted/45 focus:border-white/30"
                  />
                </div>
              </div>
              <nav
                aria-label="Conversation history"
                className="min-h-0 flex-1 space-y-1 overflow-y-auto p-2"
              >
                {visibleConversations.length === 0 && (
                  <p className="px-2 py-8 text-center text-xs leading-relaxed text-muted/60">
                    {historyQuery
                      ? `No conversations match “${historyQuery}”.`
                      : "No conversations yet. Start one above."}
                  </p>
                )}
                {visibleConversations.map((conversation) => (
                  <button
                    key={conversation.id}
                    type="button"
                    onClick={() => void selectConversation(conversation.id)}
                    className={`group flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors ${
                      conversation.id === activeId
                        ? "bg-white/10 text-white ring-1 ring-white/15"
                        : "text-muted hover:bg-white/5 hover:text-soft"
                    }`}
                  >
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-white/40 group-hover:bg-white" />
                    <span className="truncate">
                      {friendlyTitle(conversation.title) === "New conversation"
                        ? "Empty chat"
                        : friendlyTitle(conversation.title)}
                    </span>
                    <span className="ml-auto shrink-0 text-[10px] text-muted/40">
                      {formatShortDate(conversation.updatedAt)}
                    </span>
                  </button>
                ))}
              </nav>
              {historyError && (
                <p role="alert" className="border-t border-line/60 p-2 text-[11px] text-danger">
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
              animate={{ width: 340, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ type: "spring", stiffness: 380, damping: 36 }}
              className="card glass flex min-w-0 shrink-0 flex-col overflow-hidden"
            >
              <div className="flex shrink-0 items-center gap-2.5 border-b border-line/60 px-3.5 py-3.5">
                <activePanel.icon size={17} className="text-white/70" />
                <div className="min-w-0 flex-1 leading-tight">
                  <h2 className="text-sm font-semibold text-white">{activePanel.label}</h2>
                  <p className="truncate text-[11px] text-muted">{activePanel.hint}</p>
                </div>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7"
                  onClick={() => setPanel(null)}
                  aria-label="Close panel"
                >
                  <X size={15} />
                </Button>
              </div>
              <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
                {activePanel.id === "activity" ? (
                  <ActivityCenter />
                ) : activePanel.id === "prompt" ? (
                  <PromptImproverPanel />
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
                ) : activePanel.id === "jobs" ? (
                  <JobsPanel />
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
