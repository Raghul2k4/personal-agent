import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from "react";
import { AnimatePresence, motion } from "framer-motion";
import type { ChatEvent, CompanionSettings } from "@personal-agent/contracts";

import { getCompanion, sendMessage, subscribeChatEvents } from "@/lib/bridge";

type Mood = "idle" | "thinking" | "working" | "verifying" | "approval" | "done" | "error" | "talking";

const NEUTRAL: Record<Mood, string[]> = {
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
  ...NEUTRAL,
  idle: ["Bored. Say something.", "I'll just be over here being adorable.", "Boop."],
  thinking: ["I'm thinking very hard. Probably.", "Small brain, big effort.", "Calculating... okay, mostly pretending."],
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

function pick(lines: string[]): string {
  return lines[Math.floor(Math.random() * lines.length)];
}

function lineFor(mood: Mood, sass: CompanionSettings["sass"]): string {
  if (sass === "off") return pick(NEUTRAL[mood]);
  if (sass === "spicy") return pick(SPICY[mood]);
  return pick(PLAYFUL[mood]);
}

function moodFromEvent(event: ChatEvent): { mood: Mood; line?: string } | null {
  switch (event.type) {
    case "task-started":
      return { mood: "thinking" };
    case "task-step":
      if (event.status === "running" && event.title.startsWith("Call ")) {
        return { mood: "working", line: `Using ${event.title.slice(5)}... watch me.` };
      }
      if (event.title.includes("Verify") && event.status === "succeeded") {
        return { mood: "verifying" };
      }
      return null;
    case "approval-request":
      return { mood: "approval", line: `Approve ${event.tool}? I'll be quick.` };
    case "approval-resolved":
      return {
        mood: event.approved ? "working" : "idle",
        line: event.approved ? "Approved. On it." : "Denied. I'll sulk quietly.",
      };
    case "tool-result":
      return event.ok ? null : { mood: "error" };
    case "task-finished":
      return { mood: event.status === "succeeded" ? "done" : "error" };
    case "error":
      return { mood: "error" };
    case "delta":
      return { mood: "talking" };
    case "memory-saved":
      return { mood: "thinking", line: "Remembering that. You're welcome." };
    default:
      return null;
  }
}

export function CompanionPresence() {
  const [mood, setMood] = useState<Mood>("idle");
  const [bubble, setBubble] = useState(() => pick(NEUTRAL.idle));
  const [sass, setSass] = useState<CompanionSettings["sass"]>("playful");
  const [draft, setDraft] = useState("");
  const lastEvent = useRef(0);

  useEffect(() => {
    getCompanion()
      .then((settings) => setSass(settings.sass))
      .catch(() => undefined);
    let stopped: (() => void) | undefined;
    subscribeChatEvents((event) => {
      const next = moodFromEvent(event);
      if (!next) return;
      lastEvent.current = Date.now();
      setMood(next.mood);
      setBubble(next.line ?? lineFor(next.mood, sass));
    })
      .then((stop) => {
        stopped = stop;
      })
      .catch(() => undefined);
    return () => stopped?.();
  }, [sass]);

  // Idle chatter: only when nothing has happened for a while.
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (Date.now() - lastEvent.current < 12000) return;
      setMood("idle");
      setBubble(lineFor("idle", sass));
    }, 12000);
    return () => window.clearInterval(timer);
  }, [sass]);

  async function talk(event: FormEvent) {
    event.preventDefault();
    const message = draft.trim();
    if (!message) return;
    setDraft("");
    setMood("thinking");
    setBubble(lineFor("thinking", sass));
    try {
      const reply = await sendMessage({ message });
      lastEvent.current = Date.now();
      setMood("talking");
      const text = reply.reply.replace(/\s+/g, " ").trim();
      setBubble(text.length > 90 ? `${text.slice(0, 87)}…` : text);
    } catch {
      setMood("error");
      setBubble(lineFor("error", sass));
    }
  }

  const blinking = mood !== "working";

  return (
    <div
      data-tauri-drag-region
      className="flex h-screen w-screen select-none flex-col items-center justify-center gap-2 overflow-hidden bg-transparent p-2"
      style={{ WebkitAppRegion: "drag" } as CSSProperties}
    >
      <AnimatePresence mode="wait">
        <motion.div
          key={bubble}
          initial={{ opacity: 0, y: 8, scale: 0.94 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -6, scale: 0.96 }}
          transition={{ duration: 0.18 }}
          className="pointer-events-none max-w-[230px] rounded-xl border border-white/25 bg-black/90 px-3 py-2 text-center text-[11px] leading-snug text-white shadow-lg"
        >
          {bubble}
        </motion.div>
      </AnimatePresence>

      <motion.div
        animate={
          mood === "working"
            ? { scale: [1, 1.06, 1], rotate: [0, 2, -2, 0] }
            : mood === "thinking"
              ? { scale: [1, 0.96, 1] }
              : mood === "error"
                ? { rotate: [0, -8, 8, 0] }
                : { scale: [1, 1.03, 1] }
        }
        transition={{ duration: mood === "working" ? 1.1 : 2.4, repeat: Infinity }}
        className="relative flex h-24 w-24 items-center justify-center rounded-[42%] border-2 border-white/80 bg-black"
      >
        {mood === "approval" && (
          <motion.span
            animate={{ opacity: [0.4, 1, 0.4] }}
            transition={{ duration: 0.9, repeat: Infinity }}
            className="absolute -right-1 -top-1 flex h-6 w-6 items-center justify-center rounded-full border border-white bg-white text-xs font-bold text-black"
          >
            ?
          </motion.span>
        )}
        <div className="flex gap-4">
          {[0, 1].map((index) => (
            <motion.div
              key={index}
              animate={blinking ? { scaleY: [1, 1, 0.1, 1, 1] } : { scaleY: 1 }}
              transition={{ duration: 3.4, repeat: Infinity, delay: index * 0.05 }}
              className="h-3 w-2 rounded-full bg-white"
            />
          ))}
        </div>
        <motion.div
          animate={{ opacity: mood === "done" ? 1 : 0 }}
          className="absolute bottom-3 text-[9px] tracking-widest text-white/70"
        >
          ✓
        </motion.div>
      </motion.div>

      <form
        onSubmit={(event) => void talk(event)}
        style={{ WebkitAppRegion: "no-drag" } as CSSProperties}
        className="pointer-events-auto w-full max-w-[230px]"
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
