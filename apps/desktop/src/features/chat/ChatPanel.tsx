import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { listen } from "@tauri-apps/api/event";
import {
  ArrowUp,
  Check,
  CircleAlert,
  Headphones,
  Mic,
  Square,
  Volume2,
  Wrench,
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
    { title: string; status: string; detail: string | null }[]
  >([]);
  const [googleConnected, setGoogleConnected] = useState(false);
  const [seamlessMode, setSeamlessMode] = useState(
    () => localStorage.getItem("seamless-mode") === "true",
  );
  const [offlineVoice, setOfflineVoice] = useState(
    () => localStorage.getItem("voice-offline") === "true",
  );
  const [voiceStatus, setVoiceStatus] = useState<{ sttAvailable: boolean; ttsEngine: string } | null>(null);
  const [autoSpeak, setAutoSpeak] = useState(
    () => localStorage.getItem("voice-auto") === "true",
  );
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
        setSteps((current) => [
          ...current.filter((item) => item.title !== event.title),
          {
            title: event.title,
            status: event.status,
            detail: event.detail ?? null,
          },
        ].slice(-6));
      }
      if (event.type === "memory-saved") {
        setSteps((current) => [
          ...current,
          { title: "Memory saved", status: "succeeded", detail: event.content },
        ].slice(-6));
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
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-line/60 px-4">
        <CompanionMark size={20} active={!busy} />
        <span className="text-xs font-medium text-white">Conversation</span>
        <Badge tone={busy ? "accent" : "neutral"}>
          {busy ? (thinking ? "thinking…" : "working…") : "ready"}
        </Badge>
        <div className="ml-auto flex items-center gap-1.5">
          {context?.hasSummary && (
            <span
              title={context.summary.slice(0, 600)}
              className="hidden rounded border border-line px-1.5 py-0.5 text-[9px] text-muted sm:inline"
            >
              summarized
            </span>
          )}
          {context && (
            <span
              title="Approximate context size (characters ÷ 4)"
              className="hidden text-[9px] text-muted/60 sm:inline"
            >
              ~{context.approxTokens.toLocaleString()} tok · {context.messageCount} msgs
            </span>
          )}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">
        {entries.length === 0 && (
          <div className="flex h-full flex-col items-center justify-center gap-5 text-center">
            <CompanionMark size={64} />
            <div className="space-y-1.5">
              <h3 className="brand-text text-lg font-medium">I'm here.</h3>
              <p className="max-w-sm text-xs leading-relaxed text-muted">
                Ask me to work on something, search your files, run a command, or
                just talk through an idea.
              </p>
            </div>
            <div className="flex max-w-lg flex-wrap justify-center gap-2">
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
                  className="rounded-full border border-line bg-white/[0.02] px-3 py-1.5 text-[11px] text-muted transition-colors hover:border-accent/40 hover:text-white"
                >
                  {suggestion}
                </button>
              ))}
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
                <div className="mt-0.5 grid h-6 w-6 shrink-0 place-items-center rounded-full border border-line bg-elevated text-[10px] text-soft">
                  You
                </div>
              )}
              <div className={`min-w-0 max-w-[85%] ${entry.role === "user" ? "text-right" : ""}`}>
                <div
                  data-testid={`chat-${entry.role}`}
                  className={`inline-block rounded-2xl px-4 py-2.5 text-left text-[13px] leading-relaxed ${
                    entry.role === "user"
                      ? "rounded-tr-sm bg-accent/15 text-white ring-1 ring-accent/20"
                      : "rounded-tl-sm border border-line bg-elevated/70 text-soft"
                  }`}
                >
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
                          className={`flex cursor-pointer items-center gap-1.5 px-2 py-1 text-[10px] ${
                            tool.ok ? "text-success" : "text-danger"
                          }`}
                        >
                          <Wrench size={10} />
                          <span className="font-medium">{tool.tool}</span>
                          {tool.risk && tool.risk !== "low" && (
                            <span className="rounded border border-current/30 px-1 text-[9px] uppercase">
                              {tool.risk}
                            </span>
                          )}
                          {tool.durationMs !== undefined && (
                            <span className="opacity-60">{tool.durationMs}ms</span>
                          )}
                          {tool.ok ? <Check size={10} /> : <CircleAlert size={10} />}
                          <span className="ml-auto opacity-50">details</span>
                        </summary>
                        <div className="space-y-1 border-t border-white/5 px-2 py-1.5 text-[10px] text-muted">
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
            <div className="mx-auto max-w-3xl rounded-lg border border-line/60 bg-black/40 px-3 py-2">
              <p className="mb-1 text-[9px] uppercase tracking-wide text-muted/60">
                Live steps
              </p>
              {steps.map((step) => (
                <div key={step.title} className="flex items-center gap-2 text-[10px]">
                  <span
                    className={
                      step.status === "succeeded"
                        ? "text-success"
                        : step.status === "failed"
                          ? "text-danger"
                          : "text-warning"
                    }
                  >
                    ●
                  </span>
                  <span className="text-white/70">{step.title}</span>
                  <span className="text-muted/50">{step.status}</span>
                  {step.detail && (
                    <span className="truncate text-muted/40">{step.detail}</span>
                  )}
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
              className="mx-auto mt-4 max-w-3xl rounded-lg border border-danger/30 bg-danger/10 px-4 py-2 text-xs text-danger"
            >
              <span className="block break-words">{error}</span>
              {lastMessageRef.current && !busy && (
                <button
                  type="button"
                  onClick={() => void sendText(lastMessageRef.current)}
                  className="mt-2 rounded border border-danger/40 px-2 py-1 text-[10px] hover:bg-danger/10"
                >
                  Retry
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
            className="mx-4 mb-2 rounded-xl border border-warning/30 bg-warning/[0.07] p-3.5"
          >
            <div className="flex items-center gap-2">
              <Wrench size={14} className="text-warning" />
              <p className="text-xs font-medium text-warning">Approval required</p>
              <Badge tone="warning" className="ml-auto">
                {approval.tool}
              </Badge>
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-white/70">
              {approval.reason}
            </p>
            <p className="mt-1.5 break-all font-mono text-[10px] text-muted">
              {JSON.stringify(approval.args)}
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <Button size="xs" onClick={() => void resolveApproval(true, "once")}>
                <Check size={12} /> Approve once
              </Button>
              <Button
                size="xs"
                variant="outline"
                onClick={() => void resolveApproval(true, "task")}
              >
                For this task
              </Button>
              <Button
                size="xs"
                variant="ghost"
                onClick={() => void resolveApproval(true, "always")}
              >
                Always
              </Button>
              <Button
                size="xs"
                variant="danger"
                onClick={() => void resolveApproval(false, "once")}
              >
                Deny
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <div className="flex shrink-0 items-center gap-1 border-t border-line/60 px-4 py-1.5">
        {busy && taskId && (
          <Button
            type="button"
            size="xs"
            variant="outline"
            onClick={() => void cancel()}
            className="mr-1"
          >
            <Square size={10} /> Cancel task
          </Button>
        )}
        <button
          type="button"
          aria-label={listening ? "Stop listening" : "Push to talk"}
          disabled={!offlineVoice && !browserSpeech.available}
          onPointerDown={startListening}
          onPointerUp={stopListening}
          onPointerLeave={stopListening}
          className={`rounded-md p-1.5 transition-colors ${
            listening ? "bg-danger/20 text-danger" : "text-muted hover:bg-white/5 hover:text-white"
          } disabled:opacity-30`}
        >
          {listening ? <Square size={13} /> : <Mic size={14} />}
        </button>
        <button
          type="button"
          aria-label="Auto speak replies"
          aria-pressed={autoSpeak}
          onClick={toggleAutoSpeak}
          className={`rounded-md p-1.5 transition-colors ${
            autoSpeak ? "bg-accent/15 text-accent" : "text-muted hover:text-white"
          }`}
        >
          <Volume2 size={14} />
        </button>
        <button
          type="button"
          aria-label="Toggle seamless automation"
          aria-pressed={seamlessMode}
          title="Seamless automation: verified steps, approvals once per task, resumable"
          onClick={toggleSeamlessMode}
          className={`rounded-md px-2 py-1 text-[10px] ${
            seamlessMode ? "bg-accent/20 text-white" : "text-muted hover:text-white"
          }`}
        >
          Seamless {seamlessMode ? "on" : "off"}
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
          className={`rounded-md p-1.5 transition-colors ${
            offlineVoice ? "bg-accent/15 text-accent" : "text-muted hover:text-white"
          }`}
        >
          <Headphones size={14} />
        </button>
        {speaking && (
          <button
            type="button"
            onClick={() => {
              browserSpeech.cancel();
              setSpeaking(false);
            }}
            className="text-[10px] text-warning hover:text-white"
          >
            Stop speaking
          </button>
        )}
        {!browserSpeech.available && (
          <span className="text-[10px] text-muted/50">voice input unavailable</span>
        )}
      </div>

      <form onSubmit={submit} className="flex shrink-0 items-end gap-2 p-3 pt-1">
        <textarea
          id="message"
          name="message"
          aria-label="Message"
          rows={1}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onComposerKeyDown}
          placeholder="Message your companion…"
          className="max-h-32 min-h-[38px] flex-1 resize-none rounded-xl border border-line bg-black/20 px-3.5 py-2.5 text-[13px] outline-none transition-colors placeholder:text-muted/50 focus:border-accent/50 focus:bg-black/30"
        />
        <Button type="submit" size="icon" disabled={busy || draft.trim().length === 0} aria-label="Send">
          <ArrowUp size={16} />
        </Button>
      </form>
    </section>
  );
}
