import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { listen } from "@tauri-apps/api/event";
import {
  ArrowUp,
  Check,
  CircleAlert,
  Headphones,
  Info,
  Mic,
  PlugZap,
  Sparkles,
  Square,
  Volume2,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type {
  ChatEvent,
  ChatResponse,
  ConversationContext,
  MessageRecord,
} from "@personal-agent/contracts";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CompanionMark } from "@/components/CompanionMark";
import {
  cancelTask,
  decideApproval,
  getConversationContext,
  getGoogleStatus,
  notify,
  sendMessage,
  subscribeChatEvents,
  getVoiceStatus,
  synthesizeSpeech,
  transcribeAudio,
} from "@/lib/bridge";
import { browserSpeech } from "@/voice/browser";
import { useUI } from "@/store/ui";

interface ToolTrace {
  tool: string;
  ok: boolean;
  message: string;
  args?: Record<string, unknown>;
  risk?: string;
  durationMs?: number;
}

interface Entry {
  id: number;
  role: "user" | "assistant";
  text: string;
  /** Internal model reasoning, streamed live and never stored. */
  reasoning?: string;
  tools?: ToolTrace[];
  streaming?: boolean;
}

interface ApprovalRequest {
  id: string;
  tool: string;
  args: Record<string, unknown>;
  reason: string;
}

interface ChatPanelProps {
  conversationId?: string;
  initialMessages: MessageRecord[];
  onTurnComplete: (conversationId: string) => void;
}

let nextEntryId = 0;

function toEntries(messages: MessageRecord[]): Entry[] {
  return messages.map((message) => ({
    id: nextEntryId++,
    role: message.role,
    text: message.content,
  }));
}

const BASE_SUGGESTIONS = [
  "What can you do?",
  "Open Notepad for me",
  "What's my system status?",
  "Remember that I prefer short answers",
];

export function ChatPanel({
  conversationId,
  initialMessages,
  onTurnComplete,
}: ChatPanelProps) {
  const [draft, setDraft] = useState("");
  const [entries, setEntries] = useState<Entry[]>(() => toEntries(initialMessages));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [approval, setApproval] = useState<ApprovalRequest | null>(null);

  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [context, setContext] = useState<ConversationContext | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [steps, setSteps] = useState<
    { stepId: number; title: string; status: string; detail: string | null }[]
  >([]);
  const [googleConnected, setGoogleConnected] = useState(false);
  const [seamlessMode, setSeamlessMode] = useState(
    () => localStorage.getItem("seamless-mode") === "true",
  );
  const [fastMode, setFastMode] = useState(
    () => localStorage.getItem("fast-mode") === "true",
  );
  const [offlineVoice, setOfflineVoice] = useState(
    () => localStorage.getItem("voice-offline") === "true",
  );
  const [seamlessHelp, setSeamlessHelp] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState<{ sttAvailable: boolean; ttsEngine: string } | null>(null);
  const [autoSpeak, setAutoSpeak] = useState(
    () => localStorage.getItem("voice-auto") === "true",
  );
  const { setPanel, panel } = useUI();
  const activeAssistantId = useRef<number | null>(null);
  const replyRef = useRef("");
  const lastMessageRef = useRef("");
  const taskDescriptionRef = useRef("");
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setEntries(toEntries(initialMessages));
  }, [initialMessages]);

  useEffect(() => {
    getGoogleStatus()
      .then((value) => setGoogleConnected(value.connected))
      .catch(() => setGoogleConnected(false));
    getVoiceStatus().then(setVoiceStatus).catch(() => setVoiceStatus(null));
  }, []);

  useEffect(() => {
    if (!("__TAURI_INTERNALS__" in window)) return;
    let stopped = false;
    let unlisten: (() => void) | undefined;
    listen("voice-toggle", () => {
      if (recorderRef.current?.state === "recording") stopOfflineRecording();
      else void startOfflineRecording();
    })
      .then((fn) => {
        if (stopped) fn();
        else unlisten = fn;
      })
      .catch(() => undefined);
    return () => {
      stopped = true;
      unlisten?.();
    };
    // startOfflineRecording is a stable function declaration; the listener is
    // registered once for the lifetime of the chat view.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!conversationId) {
      setContext(null);
      return;
    }
    getConversationContext(conversationId)
      .then(setContext)
      .catch(() => setContext(null));
  }, [conversationId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries, approval]);

  useEffect(() => {
    let disposed = false;
    let unsubscribe: (() => void) | undefined;

    subscribeChatEvents((event: ChatEvent) => {
      if (disposed) return;
      const id = activeAssistantId.current;
      if (event.type === "reasoning" && id !== null) {
        setEntries((current) =>
          current.map((entry) =>
            entry.id === id
              ? { ...entry, reasoning: (entry.reasoning ?? "") + event.text }
              : entry,
          ),
        );
      }
      if (event.type === "delta" && id !== null) {
        replyRef.current += event.text;
        setThinking(false);
        setEntries((current) =>
          current.map((entry) =>
            entry.id === id
              ? { ...entry, text: entry.text + event.text, streaming: true }
              : entry,
          ),
        );
      }
      if (event.type === "tool-result" && id !== null) {
        setEntries((current) =>
          current.map((entry) =>
            entry.id === id
              ? {
                  ...entry,
                  tools: [
                    ...(entry.tools ?? []),
                    {
                      tool: event.tool,
                      ok: event.ok,
                      message: event.message,
                      args: event.args,
                      risk: event.risk,
                      durationMs: event.durationMs,
                    },
                  ],
                }
              : entry,
          ),
        );
      }
      if (event.type === "error") {
        setError(event.message);
        setThinking(false);
        if (id !== null) {
          setEntries((current) =>
            current.map((entry) =>
              entry.id === id
                ? { ...entry, text: entry.text || event.message, streaming: false }
                : entry,
            ),
          );
        }
      }
      if (event.type === "approval-request") {
        void notify("Approval required", `${event.tool} needs your permission.`);
        setThinking(false);
        setApproval({
          id: event.approvalId,
          tool: event.tool,
          args: event.args,
          reason: event.reason,
        });
      }
      if (event.type === "approval-resolved") setApproval(null);
      if (event.type === "task-started") {
        setTaskId(event.taskId);
        taskDescriptionRef.current = event.description;
        setSteps([]);
      }
      if (event.type === "task-step") {
        setSteps((current) =>
          [
            ...current.filter((item) => item.stepId !== event.stepId),
            {
              stepId: event.stepId,
              title: event.title,
              status: event.status,
              detail: event.detail ?? null,
            },
          ].slice(-12),
        );
      }
      if (event.type === "memory-saved") {
        setSteps((current) =>
          [
            ...current.filter((item) => item.stepId !== -event.memoryId),
            {
              stepId: -event.memoryId,
              title: "Memory saved",
              status: "succeeded",
              detail: event.content,
            },
          ].slice(-12),
        );
      }
      if (event.type === "task-finished") {
        void notify(
          event.status === "succeeded" ? "Task complete" : "Task failed",
          taskDescriptionRef.current.slice(0, 120),
        );
        setTaskId(null);
      }
      if (event.type === "task-cancelled") setTaskId(null);
      if (event.type === "done" && id !== null) {
        setEntries((current) =>
          current.map((entry) =>
            entry.id === id ? { ...entry, streaming: false } : entry,
          ),
        );
      }
    })
      .then((stop) => {
        if (disposed) stop();
        else unsubscribe = stop;
      })
      .catch(() => {
        // Event streaming is unavailable outside the Tauri runtime.
      });

    return () => {
      disposed = true;
      unsubscribe?.();
    };
  }, []);

  async function resolveApproval(
    approved: boolean,
    scope: "once" | "task" | "always" = "once",
  ) {
    if (!approval) return;
    try {
      await decideApproval(approval.id, approved, scope === "always", scope);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setApproval(null);
    }
  }

  async function sendText(message: string) {
    const text = message.trim();
    if (!text || busy) return;

    lastMessageRef.current = text;
    const assistantId = nextEntryId++;
    activeAssistantId.current = assistantId;
    replyRef.current = "";
    setDraft("");
    setError(null);
    setBusy(true);
    setThinking(true);
    setEntries((current) => [
      ...current,
      { id: nextEntryId++, role: "user", text },
      { id: assistantId, role: "assistant", text: "", streaming: true },
    ]);

    try {
      const response: ChatResponse = await sendMessage({
        message: text,
        conversationId,
        seamless: seamlessMode,
        fast: fastMode,
        planSteps: seamlessMode
          ? text
              .split(/\s+then\s+|\s*;\s*|\n+/i)
              .map((part) => part.trim())
              .filter(Boolean)
              .slice(0, 8)
          : [],
      });
      setEntries((current) =>
        current.map((entry) =>
          entry.id === assistantId && entry.text.length === 0
            ? { ...entry, text: response.reply, streaming: false }
            : { ...entry, streaming: false },
        ),
      );
      const spoken = replyRef.current || response.reply;
      if (autoSpeak && spoken.trim()) {
        if (offlineVoice) {
          setSpeaking(true);
          void synthesizeSpeech(spoken)
            .then((encoded) => {
              const audio = new Audio(`data:audio/wav;base64,${encoded}`);
              audio.onended = () => setSpeaking(false);
              audio.onerror = () => setSpeaking(false);
              void audio.play();
            })
            .catch(() => setSpeaking(false));
        } else {
          browserSpeech.speak(spoken);
          setSpeaking(true);
        }
      }
      onTurnComplete(response.conversationId);
    } catch (cause) {
      const failure = String(cause);
      setError(failure);
      setEntries((current) =>
        current.map((entry) =>
          entry.id === assistantId
            ? { ...entry, text: entry.text || failure, streaming: false }
            : entry,
        ),
      );
    } finally {
      activeAssistantId.current = null;
      setThinking(false);
      setBusy(false);
      void getConversationContext(conversationId ?? "").then(setContext).catch(() => {});
    }
  }

  async function cancel() {
    if (!taskId) return;
    try {
      await cancelTask(taskId);
      setTaskId(null);
    } catch (cause) {
      setError(String(cause));
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void sendText(draft);
  }

  function onComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendText(draft);
    }
  }

  function startListening() {
    if (offlineVoice) {
      void startOfflineRecording();
      return;
    }
    if (!browserSpeech.available || busy) return;
    browserSpeech.cancel();
    setSpeaking(false);
    browserSpeech.start((transcript) => {
      setDraft(transcript.text);
      if (transcript.final && transcript.text.trim()) {
        browserSpeech.stop();
        setListening(false);
        void sendText(transcript.text);
      }
    });
    setListening(true);
  }

  function stopListening() {
    if (offlineVoice) {
      stopOfflineRecording();
      return;
    }
    browserSpeech.stop();
    setListening(false);
  }

  async function startOfflineRecording() {
    if (busy || recorderRef.current) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => {
        if (event.data.size) chunksRef.current.push(event.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        recorderRef.current = null;
        setListening(false);
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        if (!blob.size) return;
        const bytes = new Uint8Array(await blob.arrayBuffer());
        let binary = "";
        bytes.forEach((byte) => (binary += String.fromCharCode(byte)));
        try {
          const result = await transcribeAudio(btoa(binary), "webm");
          if (result.text.trim()) void sendText(result.text.trim());
        } catch (cause) {
          setError(String(cause));
        }
      };
      recorder.start();
      recorderRef.current = recorder;
      setListening(true);
    } catch (cause) {
      setError(String(cause));
    }
  }

  function stopOfflineRecording() {
    if (recorderRef.current?.state === "recording") recorderRef.current.stop();
    else streamRef.current?.getTracks().forEach((track) => track.stop());
    setListening(false);
  }

  function toggleSeamlessMode() {
    const next = !seamlessMode;
    setSeamlessMode(next);
    localStorage.setItem("seamless-mode", String(next));
  }

  function toggleFastMode() {
    const next = !fastMode;
    setFastMode(next);
    localStorage.setItem("fast-mode", String(next));
  }

  function toggleOfflineVoice() {
    const next = !offlineVoice;
    setOfflineVoice(next);
    localStorage.setItem("voice-offline", String(next));
  }

  function toggleAutoSpeak() {
    const next = !autoSpeak;
    setAutoSpeak(next);
    localStorage.setItem("voice-auto", String(next));
    if (!next) {
      browserSpeech.cancel();
      setSpeaking(false);
    }
  }

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col" aria-label="Chat">
      <div className="flex h-12 shrink-0 items-center gap-2.5 border-b border-line/60 px-5">
        <CompanionMark size={22} active={!busy} />
        <span className="text-sm font-medium text-white">Conversation</span>
        <Badge tone={busy ? "accent" : "neutral"} className="text-[11px]">
          {busy ? (thinking ? "thinking…" : "working…") : "Ready"}
        </Badge>
        <div className="ml-auto flex items-center gap-2">
          {!panel && context?.hasSummary && (
            <span
              title={context.summary.slice(0, 600)}
              className="hidden rounded border border-line px-2 py-0.5 text-[11px] text-muted sm:inline"
            >
              summarized
            </span>
          )}
          {!panel && context && (
            <span
              title="Approximate context size (characters ÷ 4)"
              className="hidden text-[11px] text-muted/60 sm:inline"
            >
              ~{context.approxTokens.toLocaleString()} tokens · {context.messageCount} messages
            </span>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">
        {entries.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center gap-6 text-center">
            <CompanionMark size={72} />
            <div className="space-y-2">
              <h3 className="brand-text text-xl font-medium">I'm here. What should we do?</h3>
              <p className="max-w-md text-sm leading-relaxed text-muted">
                Talk naturally, ask about your files, or give me a task to carry out on
                this computer. I'll show every action before I take it.
              </p>
            </div>
            <div className="flex max-w-xl flex-wrap justify-center gap-2">
              {[
                ...BASE_SUGGESTIONS,
                ...(googleConnected
                  ? ["What's on my Google Calendar?", "Search my Gmail for invoices"]
                  : []),
              ].map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => void sendText(suggestion)}
                  className="rounded-full border border-line bg-white/[0.02] px-4 py-2 text-xs text-muted transition-colors hover:border-white/40 hover:text-white"
                >
                  {suggestion}
                </button>
              ))}
            </div>
            <div className="flex max-w-xl flex-col gap-2 rounded-xl border border-line/70 bg-white/[0.02] px-4 py-3 text-left">
              {googleConnected ? (
                <p className="text-xs text-muted">
                  <Check size={12} className="mr-1.5 inline text-white/80" />
                  Google is connected. Ask about your calendar, Gmail or Drive.
                </p>
              ) : (
                <>
                  <p className="text-xs text-muted">
                    Connect Google once to let me read your calendar, Gmail and Drive.
                  </p>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setPanel("connectors")}
                    className="self-start text-xs"
                  >
                    <PlugZap size={13} /> Set up Google
                  </Button>
                </>
              )}
              {seamlessMode && (
                <p className="border-t border-line/60 pt-2 text-xs text-muted">
                  <Sparkles size={12} className="mr-1.5 inline text-white/80" />
                  Seamless is on — try a multi-step request like “check my calendar,
                  then draft a summary”.
                </p>
              )}
            </div>
          </div>
        )}

        <div className="mx-auto flex max-w-3xl flex-col gap-4">
          {entries.map((entry) => (
            <motion.article
              key={entry.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.22 }}
              className={`message-enter flex gap-3 ${
                entry.role === "user" ? "flex-row-reverse" : ""
              }`}
            >
              {entry.role === "assistant" ? (
                <CompanionMark size={26} className="mt-0.5" />
              ) : (
                <div className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full border border-line bg-elevated text-[11px] text-soft">
                  You
                </div>
              )}
              <div className={`min-w-0 max-w-[88%] ${entry.role === "user" ? "text-right" : ""}`}>
                <div
                  data-testid={`chat-${entry.role}`}
                  className={`inline-block rounded-2xl px-4 py-2.5 text-left text-sm leading-relaxed ${
                    entry.role === "user"
                      ? "rounded-tr-sm bg-accent/15 text-white ring-1 ring-accent/20"
                      : "rounded-tl-sm border border-line bg-elevated/70 text-soft"
                  }`}
                >
                  {entry.role === "assistant" && entry.reasoning ? (
                    <details className="mb-2 border-b border-white/10 pb-2">
                      <summary className="cursor-pointer list-none text-[10px] font-semibold tracking-[0.14em] text-muted/60 uppercase transition-colors hover:text-soft [&::-webkit-details-marker]:hidden">
                        Reasoning
                        {entry.streaming && !entry.text ? " · thinking…" : ""}
                      </summary>
                      <pre className="mt-1.5 max-h-64 overflow-y-auto font-sans text-[11px] leading-relaxed whitespace-pre-wrap break-words text-muted/80">
                        {entry.reasoning}
                      </pre>
                    </details>
                  ) : null}
                  {entry.role === "assistant" && entry.text ? (
                    <div className="markdown">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>
                        {entry.text}
                      </ReactMarkdown>
                      {entry.streaming && <span className="stream-cursor" />}
                    </div>
                  ) : (
                    <span>
                      {entry.text || (entry.role === "assistant" ? "…" : "")}
                      {entry.streaming && <span className="stream-cursor" />}
                    </span>
                  )}
                </div>
                {entry.tools && entry.tools.length > 0 && (
                  <div className="mt-2 space-y-1.5">
                    {entry.tools.map((tool, index) => (
                      <details
                        key={index}
                        className={`rounded-md border ${
                          tool.ok
                            ? "border-success/25 bg-success/5"
                            : "border-danger/25 bg-danger/5"
                        }`}
                      >
                        <summary
                          className={`flex cursor-pointer items-center gap-1.5 px-2.5 py-1.5 text-[11px] ${
                            tool.ok ? "text-success" : "text-danger"
                          }`}
                        >
                          <Wrench size={12} />
                          <span className="font-medium">{tool.tool}</span>
                          {tool.risk && tool.risk !== "low" && (
                            <span className="rounded border border-current/30 px-1 text-[10px] uppercase">
                              {tool.risk}
                            </span>
                          )}
                          {tool.durationMs !== undefined && (
                            <span className="opacity-60">{tool.durationMs}ms</span>
                          )}
                          {tool.ok ? <Check size={12} /> : <CircleAlert size={12} />}
                          <span className="ml-auto opacity-50">details</span>
                        </summary>
                        <div className="space-y-1 border-t border-white/5 px-2.5 py-2 text-[11px] text-muted">
                          {tool.args && Object.keys(tool.args).length > 0 && (
                            <pre className="overflow-x-auto whitespace-pre-wrap break-all font-mono">
                              {JSON.stringify(tool.args)}
                            </pre>
                          )}
                          <p className="break-words">{tool.message}</p>
                        </div>
                      </details>
                    ))}
                  </div>
                )}
              </div>
            </motion.article>
          ))}
          {steps.length > 0 && (
            <div className="mx-auto max-w-3xl space-y-2 rounded-xl border border-line/70 bg-white/[0.02] px-4 py-3">
              <p className="text-[10px] font-semibold tracking-[0.12em] text-muted/60 uppercase">
                Live steps ·{" "}
                {steps.filter((step) => step.status === "succeeded").length}/{steps.length} done
              </p>
              {steps.map((step) => (
                <div key={step.stepId} className="flex gap-2.5 text-xs">
                  <span
                    className={`mt-0.5 shrink-0 ${
                      step.status === "succeeded"
                        ? "text-success"
                        : step.status === "failed"
                          ? "text-danger"
                          : "text-warning"
                    }`}
                  >
                    {step.status === "succeeded" ? "✓" : step.status === "failed" ? "✕" : "●"}
                  </span>
                  <div className="min-w-0">
                    <span className="text-white/85">{step.title}</span>
                    <span className="ml-2 text-[11px] text-muted/60">{step.status}</span>
                    {step.detail && (
                      <p className="mt-0.5 break-words text-[11px] text-muted/60">
                        {step.detail}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <AnimatePresence>
          {error && (
            <motion.p
              role="alert"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="mx-auto mt-4 max-w-3xl rounded-lg border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger"
            >
              <span className="block break-words">{error}</span>
              {lastMessageRef.current && !busy && (
                <button
                  type="button"
                  onClick={() => void sendText(lastMessageRef.current)}
                  className="mt-2 rounded border border-danger/40 px-3 py-1.5 text-xs hover:bg-danger/10"
                >
                  Retry request
                </button>
              )}
            </motion.p>
          )}
        </AnimatePresence>
      </div>

      <AnimatePresence>
        {approval && (
          <motion.div
            role="alertdialog"
            aria-label="Tool approval"
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 12 }}
            className="mx-4 mb-2 rounded-xl border border-white/25 bg-white/[0.06] p-4"
          >
            <div className="flex items-center gap-2.5">
              <Wrench size={16} className="text-white/80" />
              <p className="text-sm font-semibold text-white">Permission needed</p>
              <Badge tone="warning" className="ml-auto text-[11px]">
                {approval.tool}
              </Badge>
            </div>
            <p className="mt-2.5 text-sm leading-relaxed text-white/80">
              {approval.reason}
            </p>
            <details className="mt-2 text-xs text-muted">
              <summary className="w-fit cursor-pointer hover:text-white">
                See the exact request
              </summary>
              <pre className="mt-1.5 max-h-24 overflow-auto rounded-md border border-line/70 bg-black/40 p-2 font-mono text-[11px] break-all">
                {JSON.stringify(approval.args, null, 2)}
              </pre>
            </details>
            <p className="mt-3 text-[11px] text-muted">
              How long should this permission last?
            </p>
            <div className="mt-1.5 flex flex-wrap gap-2">
              <Button
                size="sm"
                title="Allow this single action only"
                onClick={() => void resolveApproval(true, "once")}
              >
                <Check size={13} /> Allow once
              </Button>
              <Button
                size="sm"
                variant="outline"
                title="Allow this tool for the rest of the current task"
                onClick={() => void resolveApproval(true, "task")}
              >
                For this task
              </Button>
              <Button
                size="sm"
                variant="ghost"
                title="Remember this tool as always allowed"
                onClick={() => void resolveApproval(true, "always")}
              >
                Always allow
              </Button>
              <Button
                size="sm"
                variant="danger"
                onClick={() => void resolveApproval(false, "once")}
              >
                Deny
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {seamlessHelp && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            className="mx-4 mt-2 overflow-hidden rounded-xl border border-line/70 bg-white/[0.03] px-4 py-3 text-xs text-muted"
          >
            <div className="flex items-center justify-between">
              <p className="font-semibold text-white">What seamless mode does</p>
              <button
                type="button"
                aria-label="Close explanation"
                onClick={() => setSeamlessHelp(false)}
                className="rounded p-0.5 hover:text-white"
              >
                <X size={13} />
              </button>
            </div>
            <ul className="mt-2 list-disc space-y-1 pl-4 leading-relaxed">
              <li>Breaks a multi-step request into a visible plan.</li>
              <li>Verifies each step before moving on; failures are surfaced, not hidden.</li>
              <li>Asks for permission once per task instead of on every action.</li>
              <li>Keeps a checkpoint so a stopped task can be resumed from Activity.</li>
            </ul>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-line/60 px-4 py-2">
        {busy && taskId && (
          <Button
            type="button"
            size="sm"
            variant="danger"
            onClick={() => void cancel()}
          >
            <Square size={12} /> Cancel task
          </Button>
        )}
        <button
          type="button"
          aria-label={listening ? "Stop listening" : "Voice input (hold to talk)"}
          title={listening ? "Stop listening" : "Hold to speak"}
          disabled={!offlineVoice && !browserSpeech.available}
          onPointerDown={startListening}
          onPointerUp={stopListening}
          onPointerLeave={stopListening}
          className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] transition-colors ${
            listening
              ? "bg-danger/20 text-danger"
              : "text-muted hover:bg-white/5 hover:text-white"
          } disabled:opacity-30`}
        >
          <Mic size={14} /> {listening ? "Listening…" : "Voice input"}
        </button>
        <button
          type="button"
          aria-label="Read replies aloud"
          aria-pressed={autoSpeak}
          title={autoSpeak ? "Turn off spoken replies" : "Read replies aloud"}
          onClick={toggleAutoSpeak}
          className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] transition-colors ${
            autoSpeak ? "bg-white/10 text-white" : "text-muted hover:text-white"
          }`}
        >
          <Volume2 size={14} /> Read aloud
        </button>
        <span className="h-4 w-px bg-white/10" aria-hidden="true" />
        <button
          type="button"
          aria-label="Toggle seamless automation"
          aria-pressed={seamlessMode}
          title="Verified multi-step tasks with one approval per task"
          onClick={toggleSeamlessMode}
          className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-[11px] transition-colors ${
            seamlessMode
              ? "bg-white/15 text-white ring-1 ring-white/25"
              : "text-muted hover:bg-white/5 hover:text-white"
          }`}
        >
          <Sparkles size={13} /> Seamless{" "}
          <span className="font-semibold">{seamlessMode ? "on" : "off"}</span>
        </button>
        <button
          type="button"
          aria-label="What is seamless mode?"
          title="What is seamless mode?"
          onClick={() => setSeamlessHelp((value) => !value)}
          className="rounded-md p-1 text-muted hover:text-white"
        >
          <Info size={13} />
        </button>
        <button
          type="button"
          aria-label="Toggle fast desktop control"
          aria-pressed={fastMode}
          title="One screenshot before and one after an action chain, instead of after every step"
          onClick={toggleFastMode}
          className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] transition-colors ${
            fastMode
              ? "bg-white/15 text-white ring-1 ring-white/25"
              : "text-muted hover:bg-white/5 hover:text-white"
          }`}
        >
          <Zap size={13} /> Fast{" "}
          <span className="font-semibold">{fastMode ? "on" : "off"}</span>
        </button>
        <button
          type="button"
          aria-label="Toggle offline voice"
          aria-pressed={offlineVoice}
          title={
            voiceStatus
              ? `Offline voice: STT ${voiceStatus.sttAvailable ? "ready" : "missing"}, TTS ${voiceStatus.ttsEngine}`
              : "Offline voice"
          }
          onClick={toggleOfflineVoice}
          className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] transition-colors ${
            offlineVoice ? "bg-white/10 text-white" : "text-muted hover:text-white"
          }`}
        >
          <Headphones size={14} /> Offline
        </button>
        {speaking && (
          <button
            type="button"
            onClick={() => {
              browserSpeech.cancel();
              setSpeaking(false);
            }}
            className="text-[11px] text-muted underline hover:text-white"
          >
            Stop speaking
          </button>
        )}
        {!browserSpeech.available && !offlineVoice && (
          <span className="text-[11px] text-muted/50">No voice input available</span>
        )}
      </div>

      <form onSubmit={submit} className="flex shrink-0 items-end gap-2 px-4 py-3 pt-1.5">
        <textarea
          id="message"
          name="message"
          aria-label="Message"
          rows={1}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onComposerKeyDown}
          placeholder="Ask anything, or describe a task…"
          className="max-h-36 min-h-11 flex-1 resize-none rounded-xl border border-line bg-black/30 px-4 py-3 text-sm outline-none transition-colors placeholder:text-muted/50 focus:border-white/40 focus:bg-black/40"
        />
        <Button
          type="submit"
          size="sm"
          className="h-11 px-4 text-xs"
          disabled={busy || draft.trim().length === 0}
        >
          Send <ArrowUp size={14} />
        </Button>
      </form>
    </section>
  );
}
