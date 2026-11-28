/**
 * Human-readable conversation titles.
 *
 * Older conversations were titled from the raw first message, which produced
 * entries like "Use ui_automation with acti…". New conversations get a clean
 * title from the agent; this helper normalizes legacy rows at display time so
 * the history list stays readable without rewriting stored data.
 */
const AUTOMATION_PREFIX = /^(?:use|call|run|please\s+use)\s+(?:ui_automation|plan_schedule|terminal|desktop_input|browser_\w+|file_\w+|google_\w+|memory_\w+)\b/i;
const ACTION_PREFIX = /^(?:use|call|run|launch|open|read|please\s+)\s+/i;
const WINDOWS_PATH = /^[A-Za-z]:\\(?:.*\\)?([^\\\s]+)/;

export function friendlyTitle(raw: string | undefined | null): string {
  let text = (raw ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "New conversation";

  if (AUTOMATION_PREFIX.test(text)) return "Automation task";

  text = text.replace(ACTION_PREFIX, "");
  const path = text.match(WINDOWS_PATH);
  if (path) text = path[1];
  text = text.replace(/^["'`\s]+|["'`\s]+$/g, "");
  if (!text) return "Automation task";

  if (text.length > 44) {
    const head = text.slice(0, 44);
    const boundary = head.lastIndexOf(" ");
    text = `${(boundary > 20 ? head.slice(0, boundary) : head).trimEnd()}…`;
  }
  return text.charAt(0).toUpperCase() + text.slice(1);
}
