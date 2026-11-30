import type { CSSProperties } from "react";
import { motion } from "framer-motion";

import { PRESETS, type Mood, type PresetId } from "@/features/companion/presets";
import { PresencePreset } from "@/features/companion/PresetArt";

/**
 * Dev-only visual harness for the companion window.
 *
 * The real presence lives in a separate Tauri window, which the Vite preview
 * cannot open. Use /?preset=cat&bubble=approval&mood=done to render one of the
 * design/bubble combinations in a normal browser tab for screenshots.
 */
export function CompanionPreview({
  preset,
  bubble,
  mood,
}: {
  preset: PresetId;
  bubble: "text" | "approval" | "question";
  mood: Mood;
}) {
  return (
    <div className="flex min-h-screen items-center justify-center gap-10 bg-neutral-800 p-10">
      {PRESETS.map((item) => (
        <div
          key={item.id}
          className={`relative flex w-[300px] flex-col items-center gap-2 rounded-2xl bg-neutral-900 p-4 ${
            item.id === preset ? "ring-1 ring-white/60" : ""
          }`}
        >
          <div className="text-[10px] uppercase tracking-widest text-white/30">
            {item.label}
          </div>
          <div className="rounded-xl border border-white/25 bg-black/90 px-3 py-2 text-center text-[11px] text-white">
            {bubble === "text" && "Done. You're welcome."}
            {bubble === "approval" && (
              <div className="space-y-2">
                <p className="text-white/60">Permission needed</p>
                <p className="font-medium">launch_application</p>
                <p className="text-white/70">Open Spotify on your desktop</p>
                <div className="flex flex-wrap justify-center gap-1">
                  {["Once", "This task", "Always", "Deny"].map((label) => (
                    <span
                      key={label}
                      className="rounded-full border border-white/40 px-2 py-0.5 text-[10px] text-white/90"
                    >
                      {label}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {bubble === "question" && (
              <div className="space-y-2">
                <p>You&apos;ve been quiet. Want me to do something useful?</p>
                <div className="flex flex-wrap justify-center gap-1">
                  {["What's open?", "Recap my day", "Just vibing"].map((label) => (
                    <span
                      key={label}
                      className="rounded-full border border-white/40 px-2 py-0.5 text-[10px] text-white/90"
                    >
                      {label}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
          <motion.div animate={{ y: [0, -2, 0] }} transition={{ duration: 2.8, repeat: Infinity }}>
            <PresencePreset preset={item.id} mood={mood} />
          </motion.div>
          <input
            aria-label="preview input"
            placeholder="Say something…"
            className="h-7 w-full max-w-[232px] rounded-md border border-white/20 bg-black/80 px-2 text-[10px] text-white placeholder:text-white/40"
            style={{ WebkitAppRegion: "no-drag" } as CSSProperties}
          />
        </div>
      ))}
    </div>
  );
}
