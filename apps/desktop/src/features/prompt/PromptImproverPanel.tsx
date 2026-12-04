import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { writeText as writeClipboard } from "@tauri-apps/plugin-clipboard-manager";
import { ArrowLeft, Check, Copy, RotateCcw, Sparkles } from "lucide-react";
import type {
  AnsweredQuestion,
  ClarifyingQuestion,
  ImprovedPrompt,
} from "@personal-agent/contracts";

import { Button } from "@/components/ui/button";
import { promptClarifyingQuestions, promptImprove } from "@/lib/bridge";

// ── shared styles ────────────────────────────────────────────────────────────

const FIELD_CLASS =
  "w-full resize-y rounded-lg border border-line bg-black/40 px-3 py-2 text-xs leading-relaxed text-soft outline-none placeholder:text-muted/50 focus:border-white/40";

const LABEL_CLASS =
  "text-[10px] font-semibold tracking-[0.14em] text-muted/55 uppercase";

// ── small pieces ─────────────────────────────────────────────────────────────

function FactList({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className={LABEL_CLASS}>{title}</p>
      <ul className="mt-1 space-y-1 text-[11px] leading-relaxed text-soft/85">
        {items.map((item) => (
          <li key={item} className="flex gap-1.5">
            <span aria-hidden className="text-muted/50">
              •
            </span>
            <span className="min-w-0 break-words">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function HonestNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-line/70 bg-white/[0.03] px-2.5 py-2 text-[11px] leading-relaxed text-muted">
      {children}
    </p>
  );
}

/** Copy without assuming the async clipboard API is allowed in the webview. */
async function copyText(text: string): Promise<boolean> {
  if (typeof window !== "undefined" && "__TAURI_INTERNALS__" in window) {
    try {
      await writeClipboard(text);
      return true;
    } catch {
      // Permission or runtime failure; try the web fallbacks below.
    }
  }
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Browser preview denied the async API; fall back to a selection copy.
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

// ── panel ────────────────────────────────────────────────────────────────────

type Busy = "questions" | "improve" | null;

export function PromptImproverPanel() {
  const [draft, setDraft] = useState("");
  const [questions, setQuestions] = useState<ClarifyingQuestion[] | null>(null);
  const [notes, setNotes] = useState("");
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<Record<string, boolean>>({});
  const [result, setResult] = useState<ImprovedPrompt | null>(null);
  const [edited, setEdited] = useState("");
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const copiedTimer = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (copiedTimer.current !== null) window.clearTimeout(copiedTimer.current);
    },
    [],
  );

  const answered: AnsweredQuestion[] = useMemo(
    () =>
      (questions ?? [])
        .map((question) => ({
          questionId: question.id,
          question: question.question,
          answer: (answers[question.id] ?? "").trim(),
        }))
        .filter((item) => item.answer.length > 0),
    [answers, questions],
  );

  async function askQuestions() {
    const prompt = draft.trim();
    if (!prompt || busy) return;
    setBusy("questions");
    setError(null);
    setCopied(false);
    try {
      const response = await promptClarifyingQuestions(prompt);
      setQuestions(response.questions);
      setNotes(response.notes);
      setAnswers({});
      setSkipped({});
      setResult(null);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(null);
    }
  }

  async function improve() {
    const prompt = draft.trim();
    if (!prompt || busy) return;
    setBusy("improve");
    setError(null);
    setCopied(false);
    try {
      const response = await promptImprove(prompt, answered);
      setResult(response);
      setEdited(response.improvedPrompt);
    } catch (cause) {
      setError(String(cause));
    } finally {
      setBusy(null);
    }
  }

  async function copy() {
    if (!edited.trim()) return;
    if (await copyText(edited)) {
      setCopied(true);
      setError(null);
      if (copiedTimer.current !== null) window.clearTimeout(copiedTimer.current);
      copiedTimer.current = window.setTimeout(() => setCopied(false), 1600);
    } else {
      setError("Clipboard is unavailable here — select the text and copy it manually.");
    }
  }

  function chooseAnswer(question: ClarifyingQuestion, value: string) {
    setSkipped((prev) => ({ ...prev, [question.id]: false }));
    setAnswers((prev) => ({
      ...prev,
      [question.id]: prev[question.id] === value ? "" : value,
    }));
  }

  function skip(question: ClarifyingQuestion) {
    setAnswers((prev) => ({ ...prev, [question.id]: "" }));
    setSkipped((prev) => ({ ...prev, [question.id]: true }));
  }

  function answerLater() {
    setQuestions(null);
    setNotes("");
    setAnswers({});
    setSkipped({});
    setError(null);
  }

  function reviseAnswers() {
    setResult(null);
    setEdited("");
    setCopied(false);
    setError(null);
  }

  function startOver() {
    setDraft("");
    setQuestions(null);
    setNotes("");
    setAnswers({});
    setSkipped({});
    setResult(null);
    setEdited("");
    setCopied(false);
    setError(null);
    setBusy(null);
  }

  const hasFallback = Boolean(result?.honestFallback);

  return (
    <div className="min-h-0 flex-1 space-y-3.5 overflow-y-auto p-3.5 text-xs">
      {/* ── stage 1: the rough prompt ───────────────────────────────────── */}
      {!result && questions === null && (
        <>
          <div className="space-y-1.5">
            <label htmlFor="prompt-improper-draft" className={LABEL_CLASS}>
              Your rough prompt
            </label>
            <textarea
              id="prompt-improper-draft"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
                  event.preventDefault();
                  void askQuestions();
                }
              }}
              placeholder="Say everything you want — goal, context, constraints, audience, examples, what “done” looks like…"
              className={`${FIELD_CLASS} min-h-32`}
            />
            <p className="text-[11px] leading-relaxed text-muted/70">
              Next: a few optional questions with suggested answers, then a detailed rewrite that
              keeps every fact you gave. No tools run; nothing changes on your computer.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="subtle"
              size="sm"
              className="text-xs"
              disabled={!draft.trim() || busy !== null}
              onClick={() => void askQuestions()}
            >
              <Sparkles size={14} />
              {busy === "questions" ? "Thinking…" : "Ask clarifying questions"}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="text-xs"
              disabled={!draft.trim() || busy !== null}
              onClick={() => void improve()}
            >
              Skip questions
            </Button>
          </div>
          <p className="text-[10px] text-muted/45">Ctrl+Enter to ask.</p>
        </>
      )}

      {/* ── stage 2: optional clarifying questions ─────────────────────── */}
      {!result && questions !== null && (
        <>
          <div className="flex items-center justify-between gap-2">
            <p className={LABEL_CLASS}>
              {questions.length > 0
                ? `${questions.length} optional question${questions.length === 1 ? "" : "s"}`
                : "No questions this time"}
            </p>
            <Button
              variant="ghost"
              size="xs"
              className="text-[11px]"
              onClick={answerLater}
            >
              <ArrowLeft size={13} /> Edit prompt
            </Button>
          </div>

          <HonestNote>
            Suggested answers are only suggestions — not facts about you. Answer, type your own, or
            skip any question. Your prompt is used unchanged either way.
          </HonestNote>

          {questions.length === 0 && notes && (
            <p className="text-[11px] leading-relaxed text-muted/80">{notes}</p>
          )}

          <div className="space-y-2.5">
            {questions.map((question, index) => {
              const value = answers[question.id] ?? "";
              const isSkipped = Boolean(skipped[question.id]);
              return (
                <div
                  key={question.id}
                  className={`space-y-2 rounded-xl border p-2.5 transition-colors ${
                    isSkipped
                      ? "border-line/40 bg-white/[0.01] opacity-60"
                      : "border-line/70 bg-white/[0.02]"
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-line text-[9px] text-muted">
                      {index + 1}
                    </span>
                    <p className="min-w-0 flex-1 text-[11.5px] leading-snug text-soft">
                      {question.question}
                    </p>
                  </div>
                  {question.why && (
                    <p className="pl-6 text-[10.5px] leading-relaxed text-muted/65">
                      Why: {question.why}
                    </p>
                  )}

                  {question.suggestedAnswers.length > 0 && (
                    <div className="flex flex-wrap gap-1 pl-6">
                      {question.suggestedAnswers.map((suggestion) => {
                        const chosen = value === suggestion;
                        return (
                          <button
                            key={suggestion}
                            type="button"
                            aria-pressed={chosen}
                            onClick={() => chooseAnswer(question, suggestion)}
                            className={`max-w-full truncate rounded-full border px-2 py-1 text-[10.5px] transition-colors ${
                              chosen
                                ? "border-white/40 bg-white/15 text-white"
                                : "border-line bg-black/30 text-muted hover:border-white/25 hover:text-soft"
                            }`}
                          >
                            {suggestion}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {question.allowFreeform && (
                    <input
                      type="text"
                      aria-label={`Your answer to: ${question.question}`}
                      value={value}
                      onChange={(event) => {
                        const next = event.target.value;
                        setSkipped((prev) => ({ ...prev, [question.id]: false }));
                        setAnswers((prev) => ({ ...prev, [question.id]: next }));
                      }}
                      placeholder="Your own answer (optional)"
                      className="ml-6 h-8 w-[calc(100%-1.5rem)] rounded-lg border border-line bg-black/40 px-2.5 text-[11px] text-soft outline-none placeholder:text-muted/40 focus:border-white/40"
                    />
                  )}

                  {question.skippable && (
                    <div className="flex justify-end pl-6">
                      <button
                        type="button"
                        onClick={() => skip(question)}
                        className="text-[10.5px] text-muted/60 underline-offset-2 transition-colors hover:text-soft hover:underline"
                      >
                        {isSkipped ? "Skipped" : "Skip this question"}
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="subtle"
              size="sm"
              className="text-xs"
              disabled={busy !== null}
              onClick={() => void improve()}
            >
              <Sparkles size={14} />
              {busy === "improve" ? "Writing…" : "Improve my prompt"}
            </Button>
            <span className="text-[10.5px] text-muted/55">
              {answered.length === 0
                ? "No answers yet — that's fine."
                : `${answered.length} answer${answered.length === 1 ? "" : "s"} included`}
            </span>
          </div>
        </>
      )}

      {/* ── stage 3: the improved prompt ───────────────────────────────── */}
      {result && (
        <>
          <div className="flex items-center justify-between gap-2">
            <p className={LABEL_CLASS}>Improved prompt</p>
            <div className="flex items-center gap-1">
              <Button variant="ghost" size="xs" className="text-[11px]" onClick={reviseAnswers}>
                <ArrowLeft size={13} /> Answers
              </Button>
              <Button variant="ghost" size="xs" className="text-[11px]" onClick={startOver}>
                <RotateCcw size={13} /> Start over
              </Button>
            </div>
          </div>

          {hasFallback && (
            <HonestNote>
              The model couldn't be reached, so this is your original prompt, unchanged. Nothing was
              invented or lost.
            </HonestNote>
          )}

          <textarea
            aria-label="Improved prompt (editable)"
            value={edited}
            onChange={(event) => {
              setEdited(event.target.value);
              setCopied(false);
            }}
            className={`${FIELD_CLASS} min-h-52`}
          />

          <div className="flex items-center gap-2">
            <Button
              variant="subtle"
              size="sm"
              className="text-xs"
              disabled={!edited.trim()}
              onClick={() => void copy()}
            >
              {copied ? <Check size={14} /> : <Copy size={14} />}
              {copied ? "Copied" : "Copy prompt"}
            </Button>
            <span className="text-[10.5px] text-muted/50">
              Edit it here before copying. Anything from your answers that the rewrite omitted is
              appended verbatim at the end.
            </span>
          </div>

          <div className="space-y-3 border-t border-line/60 pt-3">
            <FactList title="Changed" items={result.changes} />
            <FactList title="Kept from your prompt" items={result.preserved} />
            <FactList title="Assumptions" items={result.assumptions} />
            <FactList title="Still open" items={result.openQuestions} />

            {result.answered.length > 0 && (
              <details className="group">
                <summary className="cursor-pointer list-none text-[10px] font-semibold tracking-[0.14em] text-muted/55 uppercase transition-colors hover:text-soft">
                  Your answers ({result.answered.length})
                </summary>
                <ul className="mt-1.5 space-y-1.5 text-[11px] leading-relaxed text-soft/85">
                  {result.answered.map((item) => (
                    <li key={`${item.questionId}-${item.question}`}>
                      <span className="text-muted/60">{item.question}</span>
                      <br />
                      {item.answer}
                    </li>
                  ))}
                </ul>
              </details>
            )}

            <details>
              <summary className="cursor-pointer list-none text-[10px] font-semibold tracking-[0.14em] text-muted/55 uppercase transition-colors hover:text-soft">
                Original (always kept)
              </summary>
              <pre className="mt-1.5 max-h-40 overflow-auto rounded-lg border border-line/60 bg-black/40 p-2 text-[11px] leading-relaxed whitespace-pre-wrap text-muted">
                {result.original}
              </pre>
            </details>
          </div>
        </>
      )}

      {error && (
        <p role="alert" className="text-[11px] leading-relaxed text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
