import { useEffect, useState } from "react";
import type { CalendarEventRecord, CalendarMode } from "@personal-agent/contracts";

import {
  getCalendarMode,
  listCalendarEvents,
  setCalendarMode,
} from "@/lib/bridge";

export function CalendarPanel() {
  const [events, setEvents] = useState<CalendarEventRecord[]>([]);
  const [mode, setMode] = useState<CalendarMode>("suggest");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    try {
      setEvents(await listCalendarEvents());
      setMode(await getCalendarMode());
    } catch (cause) {
      setError(String(cause));
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function changeMode(next: CalendarMode) {
    try {
      setMode(await setCalendarMode(next));
    } catch (cause) {
      setError(String(cause));
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto p-3" data-testid="calendar-panel">
      <p className="mb-2 text-[11px] text-white/40">Scheduling mode</p>
      <div className="mb-4 flex gap-1">
        {(["read-only", "suggest"] as const).map((option) => (
          <button
            key={option}
            type="button"
            aria-pressed={mode === option}
            onClick={() => void changeMode(option)}
            className={`flex-1 rounded-md px-2 py-1 text-[11px] ${
              mode === option
                ? "bg-accent/20 text-white"
                : "text-white/40 hover:text-white"
            }`}
          >
            {option}
          </button>
        ))}
      </div>
      {mode === "suggest" && (
        <p className="mb-3 text-[10px] text-white/40">
          Creating an event always asks for approval. Ask the assistant to
          &ldquo;schedule X tomorrow at 3pm&rdquo;.
        </p>
      )}

      <h3 className="mb-1 text-[11px] uppercase tracking-wide text-white/40">
        Upcoming
      </h3>
      {events.length === 0 && (
        <p className="text-xs text-white/40">No calendar events.</p>
      )}
      <ul className="space-y-2">
        {events.map((event) => (
          <li key={event.id} className="rounded-md border border-white/10 p-2 text-xs">
            <p className="text-white/80">{event.title}</p>
            <p className="text-[10px] text-white/40">
              {event.startAt.replace("T", " ").slice(0, 16)} · {event.source}
            </p>
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-3 text-[10px] text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
