import { useCallback, useEffect, useRef, useState, type CSSProperties, type FormEvent, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { listen } from "@tauri-apps/api/event";
import type { ChatEvent, CompanionSettings } from "@personal-agent/contracts";

import {
  decideApproval,
  getCompanion,
  sendMessage,
  setCompanion,
  subscribeChatEvents,
} from "@/lib/bridge";
import {
  PRESETS,
  type Mood,
  type PresetId,
} from "@/features/companion/presets";
import { PresencePreset } from "@/features/companion/PresetArt";

const TONE: Record<Mood, string[]> = {
  idle: ["Waiting for something useful to do.", "Here if you need me.", "Just hanging out."],
  thinking: ["Let me think about that.", "Working it out.", "One moment."],
  working: ["Working on it.", "Still going.", "Almost there."],
  verifying: ["Let me check that actually worked.", "Verifying the result."],
  approval: ["This needs your approval.", "Can I go ahead?", "Waiting on you."],
  done: ["Done.", "Finished.", "All set."],
  error: ["Something went wrong.", "That did not work.", "I hit a snag."],
  talking: ["Go on, I'm listening.", "What's on your mind?"],
};

const PLAYFUL: Record<Mood, string[]> = {
  ...TONE,
  idle: ["Bored. Say something.", "I'll just be over here being adorable.", "Boop."],
  thinking: ["I'm thinking very hard. Probably.", "Small brain, big effort.", "Calculating… okay, mostly pretending."],
  working: ["Look at me go.", "Doing the thing. The thing is hard.", "Busy. Very busy. Probably."],
  verifying: ["Wait, did that actually work? Let me check.", "Double-checking your luck."],
  approval: ["Need your okay. Pretty please?", "I could do this alone, but rules.", "Sign here, human."],
  done: ["Done. You're welcome.", "I did all the work again, didn't I?", "Ta-da. Try to act surprised."],
  error: ["Well that went well. It didn't.", "Oops. You saw nothing.", "I blame the computer."],
  talking: ["Ooh, gossip time?", "Tell me more. I'm easily amused."],
};

const SPICY: Record<Mood, string[]> = {
  ...PLAYFUL,
  idle: ["You're ignoring me. Rude.", "I'm a companion, not a decoration. Actually, I'm both."],
  thinking: ["Give me a second, I'm not a search engine.", "Wow, another hard request. My day is full."],
  working: ["Yes yes, I'm working. Stop hovering.", "Doing the thing you can't be bothered to do."],
  verifying: ["You never check my work, so I will.", "Let's make sure I wasn't genius by accident."],
  approval: ["I need permission. Yes, again. No, I won't stop asking.", "The little lock icon says no."],
  done: ["Finished. Try not to take credit.", "There. I fixed your problem. Again."],
  error: ["That one's on me. Or you. Let's say me.", "Spectacular failure. Ten out of ten."],
};

type Choice = { label: string; prompt?: string };

type Bubble =
  | { kind: "text"; text: string }
  | { kind: "approval"; id: string; tool: string; reason: string }
  | { kind: "question"; text: string; choices: Choice[] };

const IDLE_QUESTIONS: Record<CompanionSettings["sass"], Array<{ text: string; choices: Choice[] }>> = {
  off: [
    {
      text: "Want a recap of what I did today?",
      choices: [
        { label: "Recap", prompt: "Summarize everything you did for me today." },
        { label: "Later" },
      ],
    },
    {
      text: "Anything I should remember?",
      choices: [{ label: "Save a note", prompt: "Remember this: " }, { label: "No" }],
    },
  ],
  playful: [
    {
      text: "You've been quiet. Want me to do something useful?",
      choices: [
        { label: "What's open?", prompt: "Which windows and apps are open right now?" },
        { label: "Recap my day", prompt: "Summarize everything you did for me today." },
        { label: "Just vibing" },
      ],
    },
    {
      text: "Should I tidy something up?",
      choices: [
        { label: "Downloads", prompt: "Look at my Downloads folder and suggest how to organize it." },
        { label: "Nothing" },
      ],
    },
    {
      text: "Want me to keep an eye on something?",
      choices: [
        { label: "System health", prompt: "Check CPU, RAM and disk, then tell me if anything looks off." },
        { label: "Not now" },
      ],
    },
  ],
  spicy: [
    {
      text: "You've been staring at that for a while. Need help or company?",
      choices: [
        { label: "Help", prompt: "Look at what I'm doing and offer one concrete way to help." },
        { label: "Company" },
        { label: "Go away" },
      ],
    },
    {
      text: "I could clean up your mess. Want me to?",
      choices: [
        { label: "Check Downloads", prompt: "Look at my Downloads folder and suggest how to organize it." },
        { label: "Smug mode" },
        { label: "No" },
      ],
    },
    {
      text: "Still working? Impressive. Want a status check instead of praise?",
      choices: [
        { label: "Status", prompt: "Check CPU, RAM and disk, then tell me if anything looks off." },
        { label: "Praise me", prompt: "Say something nice about how hard I'm working." },
      ],
    },
  ],
};

function pick<T>(items: T[]): T {
  return items[Math.floor(Math.random() * items.length)];
}

function lineFor(mood: Mood, sass: CompanionSettings["sass"]): string {
  if (sass === "off") return pick(TONE[mood]);
  if (sass === "spicy") return pick(SPICY[mood]);
  return pick(PLAYFUL[mood]);
}

function clip(text: string, limit = 110): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > limit ? `${flat.slice(0, limit - 1)}…` : flat;
}

function moodFromEvent(event: ChatEvent): Mood | null {
  switch (event.type) {
    case "task-started":
      return "thinking";
    case "task-step":
      if (event.status === "running" && event.title.startsWith("Call ")) return "working";
      if (event.title.includes("Verify") && event.status === "succeeded") return "verifying";
      return null;
    case "approval-request":
      return "approval";
    case "approval-resolved":
      return event.approved ? "working" : "idle";
    case "tool-result":
      return event.ok ? null : "error";
    case "task-finished":
      return event.status === "succeeded" ? "done" : "error";
    case "error":
      return "error";
    case "delta":
      return "talking";
    case "memory-saved":
      return "thinking";
    default:
      return null;
  }
}

const isTauri = "__TAURI_INTERNALS__" in window;

export function CompanionPresence() {
  const [settings, setSettings] = useState<CompanionSettings | null>(null);
  const [mood, setMood] = useState<Mood>("idle");
  const [bubble, setBubble] = useState<Bubble>({ kind: "text", text: pick(TONE.idle) });
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const settingsRef = useRef<CompanionSettings | null>(null);
  const lastEvent = useRef(Date.now());
  const bubbleRef = useRef<Bubble>(bubble);

  useEffect(() => {
    bubbleRef.current = bubble;
  }, [bubble]);

  const sass = settings?.sass ?? "playful";
  const preset: PresetId = settings?.presencePreset ?? "blob";

  const applySettings = useCallback((next: CompanionSettings) => {
    settingsRef.current = next;
    setSettings(next);
  }, []);

  const say = useCallback(
    (nextMood: Mood, text?: string) => {
      lastEvent.current = Date.now();
      setMood(nextMood);
      setBubble({ kind: "text", text: text ?? lineFor(nextMood, sass) });
    },
    [sass],
  );

  useEffect(() => {
    getCompanion()
      .then(applySettings)
      .catch(() => undefined);
  }, [applySettings]);

  // Real agent events drive both the mood and the bubble.
  useEffect(() => {
    let stopped: (() => void) | undefined;
    subscribeChatEvents((event) => {
      const next = moodFromEvent(event);
      if (!next) return;

      if (event.type === "runtime-fallback") {
        say("thinking", `Local wasn't available — switching to ${event.to}.`);
        return;
      }
      if (event.type === "runtime-selected") {
        lastEvent.current = Date.now();
        return;
      }
      if (event.type === "approval-request") {
        lastEvent.current = Date.now();
        setMood("approval");
        setBubble({
          kind: "approval",
          id: event.approvalId,
          tool: event.tool,
          reason: clip(event.reason),
        });
        return;
      }
      if (event.type === "approval-resolved") {
        say(event.approved ? "working" : "idle", event.approved ? "Approved. On it." : "Denied. I'll sulk quietly.");
        return;
      }
      if (event.type === "task-finished") {
        if (event.status === "succeeded") {
          say("done");
          setBubble({
            kind: "question",
            text: lineFor("done", sass),
            choices: [
              { label: "What did you do?", prompt: "Explain exactly what you just did and how you verified it." },
              { label: "Nothing else" },
            ],
          });
        } else {
          say("error");
          setBubble({
            kind: "question",
            text: lineFor("error", sass),
            choices: [
              { label: "Explain", prompt: "Explain why that failed and what I should do next." },
              { label: "Drop it" },
            ],
          });
        }
        return;
      }
      if (event.type === "delta") {
        lastEvent.current = Date.now();
        setMood("talking");
        return; // keep whichever bubble is showing while text streams
      }
      say(next);
    })
      .then((stop) => {
        stopped = stop;
      })
      .catch(() => undefined);
    return () => stopped?.();
  }, [say, sass]);

  // Preset changes from Settings, plus the live cycle hotkey.
  useEffect(() => {
    if (!isTauri) return;
    const stops: Array<() => void> = [];
    void listen<string>("companion-preset", (event) => {
      const value = event.payload as PresetId;
      const current = settingsRef.current;
      if (!current || !PRESETS.some((item) => item.id === value)) return;
      applySettings({ ...current, presencePreset: value });
    }).then((stop) => stops.push(stop));

    void listen("companion-cycle-preset", () => {
      const current = settingsRef.current;
      if (!current) return;
      const index = PRESETS.findIndex((item) => item.id === current.presencePreset);
      const next = PRESETS[(index + 1) % PRESETS.length];
      const updated = { ...current, presencePreset: next.id };
      applySettings(updated);
      setBubble({ kind: "text", text: `${next.label} it is.` });
      void setCompanion(updated).catch(() => undefined);
    }).then((stop) => stops.push(stop));

    return () => stops.forEach((stop) => stop());
  }, [applySettings]);

  // Idle chatter and the occasional question, never over an open approval.
  useEffect(() => {
    const timer = window.setInterval(() => {
      const quietFor = Date.now() - lastEvent.current;
      if (quietFor < 12000) return;
      if (bubbleRef.current.kind !== "text") return;
      setMood("idle");
      setBubble({ kind: "text", text: lineFor("idle", sass) });
    }, 12000);
    return () => window.clearInterval(timer);
  }, [sass]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (Date.now() - lastEvent.current < 60000) return;
      if (bubbleRef.current.kind !== "text") return;
      const bank = IDLE_QUESTIONS[sass];
      if (!bank.length) return;
      setMood("talking");
      setBubble({ kind: "question", ...pick(bank) });
      lastEvent.current = Date.now();
    }, 45000);
    return () => window.clearInterval(timer);
  }, [sass]);

  async function ask(prompt: string) {
    setDraft("");
    setMood("thinking");
    setBubble({ kind: "text", text: lineFor("thinking", sass) });
    try {
      const reply = await sendMessage({ message: prompt });
      lastEvent.current = Date.now();
      setMood("talking");
      setBubble({ kind: "text", text: clip(reply.reply, 140) });
    } catch {
      say("error");
    }
  }

  async function talk(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message) return;
    await ask(message);
  }

  async function resolve(approved: boolean, scope: "once" | "task" | "always") {
    if (bubble.kind !== "approval" || busy) return;
    setBusy(true);
    try {
      await decideApproval(bubble.id, approved, scope === "always", scope);
      setBubble({
        kind: "text",
        text: approved ? "Approved. Going ahead." : "Denied. Not touching it.",
      });
      setMood(approved ? "working" : "idle");
    } catch {
      setBubble({ kind: "text", text: "That approval expired before I could use it." });
      setMood("error");
    } finally {
      setBusy(false);
    }
  }

  function choose(choice: Choice) {
    if (!choice.prompt) {
      say("idle");
      return;
    }
    void ask(choice.prompt);
  }

  const interactive = bubble.kind !== "text";

  return (
    <div
      data-tauri-drag-region
      className="relative flex h-screen w-screen select-none flex-col items-center justify-center gap-2 overflow-hidden bg-transparent p-2"
      style={{ WebkitAppRegion: "drag" } as CSSProperties}
    >
      <AnimatePresence mode="wait">
        <motion.div
          key={bubble.kind === "text" ? bubble.text : bubble.kind === "approval" ? bubble.id : bubble.text}
          initial={{ opacity: 0, y: 8, scale: 0.94 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -6, scale: 0.96 }}
          transition={{ duration: 0.18 }}
          style={{ WebkitAppRegion: "no-drag" } as CSSProperties}
          className={`relative max-w-[266px] rounded-xl border bg-black/90 px-3 py-2 text-center text-[11px] leading-snug text-white shadow-lg ${
            bubble.kind === "approval" ? "border-white/70" : "border-white/25"
          } ${interactive ? "pointer-events-auto" : "pointer-events-none"}`}
        >
          {bubble.kind === "text" && bubble.text}

          {bubble.kind === "approval" && (
            <div className="space-y-2">
              <p className="text-white/60">Permission needed</p>
              <p className="font-medium">{bubble.tool}</p>
              <p className="text-white/70">{bubble.reason}</p>
              <div className="flex flex-wrap justify-center gap-1">
                <BubbleButton onClick={() => void resolve(true, "once")} disabled={busy}>
                  Once
                </BubbleButton>
                <BubbleButton onClick={() => void resolve(true, "task")} disabled={busy}>
                  This task
                </BubbleButton>
                <BubbleButton onClick={() => void resolve(true, "always")} disabled={busy}>
                  Always
                </BubbleButton>
                <BubbleButton onClick={() => void resolve(false, "once")} disabled={busy}>
                  Deny
                </BubbleButton>
              </div>
            </div>
          )}

          {bubble.kind === "question" && (
            <div className="space-y-2">
              <p>{bubble.text}</p>
              <div className="flex flex-wrap justify-center gap-1">
                {bubble.choices.map((choice) => (
                  <BubbleButton key={choice.label} onClick={() => choose(choice)} disabled={busy}>
                    {choice.label}
                  </BubbleButton>
                ))}
              </div>
            </div>
          )}
        </motion.div>
      </AnimatePresence>

      <motion.div animate={{ y: [0, -2, 0] }} transition={{ duration: 2.8, repeat: Infinity }}>
        <PresencePreset preset={preset} mood={mood} />
      </motion.div>

      {mood === "approval" && (
        <motion.span
          animate={{ opacity: [0.4, 1, 0.4] }}
          transition={{ duration: 0.9, repeat: Infinity }}
          className="absolute right-6 top-6 flex h-6 w-6 items-center justify-center rounded-full border border-white bg-white text-xs font-bold text-black"
        >
          ?
        </motion.span>
      )}

      <form
        onSubmit={(event) => void talk(event)}
        style={{ WebkitAppRegion: "no-drag" } as CSSProperties}
        className="pointer-events-auto w-full max-w-[232px]"
      >
        <input
          aria-label="Talk to your companion"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Say something…"
          className="h-7 w-full rounded-md border border-white/20 bg-black/80 px-2 text-[10px] text-white outline-none placeholder:text-white/40 focus:border-white/50"
        />
      </form>
    </div>
  );
}

function BubbleButton({
  children,
  onClick,
  disabled,
}: {
  children: ReactNode;
  onClick: () => void;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="rounded-full border border-white/40 px-2 py-0.5 text-[10px] text-white/90 transition hover:border-white hover:bg-white hover:text-black disabled:opacity-40"
    >
      {children}
    </button>
  );
}
