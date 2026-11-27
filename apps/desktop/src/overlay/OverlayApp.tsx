import { useEffect, useRef, useState, type FormEvent } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { ArrowUp, X } from "lucide-react";
import type { ChatEvent, DesktopContext } from "@personal-agent/contracts";

import {
  getDesktopContext,
  sendMessage,
  subscribeChatEvents,
} from "@/lib/bridge";

const QUICK = [
  "Summarise my screen",
  "Explain this error",
  "What should I do next?",
];

export function OverlayApp() {
  const [context, setContext] = useState<DesktopContext | null>(null);
  const [draft, setDraft] = useState("");
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState(false);
  const activeReply = useRef("");

  useEffect(() => {
    const refresh = () => {
      getDesktopContext().then(setContext).catch(() => setContext(null));
    };
    refresh();
    const timer = window.setInterval(refresh, 2500);
    let unsubscribe: (() => void) | undefined;
    subscribeChatEvents((event: ChatEvent) => {
      if (event.type === "delta") {
        activeReply.current += event.text;
        setReply(activeReply.current);
      }
    })
      .then((stop) => {
        unsubscribe = stop;
      })
      .catch(() => undefined);
    return () => {
      window.clearInterval(timer);
      unsubscribe?.();
    };
  }, []);

  async function ask(message: string) {
    const text = message.trim();
    if (!text || busy) return;
    setBusy(true);
    setReply("");
    activeReply.current = "";
    setDraft("");
    const ctx = [
      context?.windowTitle ? `Active window: ${context.windowTitle}` : "",
      context?.selectedText ? `Selected text: ${context.selectedText}` : "",
      context?.clipboardText ? `Clipboard: ${context.clipboardText.slice(0, 600)}` : "",
    ]
      .filter(Boolean)
      .join("\n");
    try {
      await sendMessage({ message: ctx ? `${ctx}\n\n${text}` : text });
    } catch (cause) {
      setReply(String(cause));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(draft);
  }

  function close() {
    const win = getCurrentWindow();
    void win.hide();
  }

  return (
    <div className="h-screen w-screen select-none overflow-hidden rounded-xl border border-white/15 bg-[#08080a]/95 text-white shadow-2xl backdrop-blur-xl">
      <div className="flex items-center gap-2 border-b border-white/10 px-3 py-2">
        <span className="text-xs font-semibold tracking-wide">Companion</span>
        <span className="truncate text-[10px] text-white/40">
          {context?.windowTitle || "no active window"}
        </span>
        <button
          type="button"
          aria-label="Close overlay"
          onClick={close}
          className="ml-auto rounded p-1 text-white/40 hover:bg-white/10 hover:text-white"
        >
          <X size={13} />
        </button>
      </div>

      <div className="max-h-[90px] overflow-y-auto px-3 py-2 text-[11px] leading-relaxed text-white/70">
        {reply || "Ask anything about what is on your screen. Alt+Space toggles this bar."}
      </div>

      <div className="flex flex-wrap gap-1 px-3 pb-1">
        {QUICK.map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => void ask(item)}
            className="rounded-full border border-white/10 px-2 py-0.5 text-[10px] text-white/50 hover:border-white/30 hover:text-white"
          >
            {item}
          </button>
        ))}
      </div>

      <form onSubmit={submit} className="flex items-center gap-2 px-3 py-2">
        <input
          aria-label="Ask companion"
          autoFocus
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Ask your companion…"
          className="h-8 flex-1 rounded-md border border-white/15 bg-white/5 px-2.5 text-xs outline-none placeholder:text-white/30 focus:border-white/40"
        />
        <button
          type="submit"
          aria-label="Send"
          disabled={busy || !draft.trim()}
          className="grid h-8 w-8 place-items-center rounded-md bg-white text-black disabled:opacity-40"
        >
          <ArrowUp size={14} />
        </button>
      </form>
    </div>
  );
}
