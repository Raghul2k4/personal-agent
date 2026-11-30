import { motion } from "framer-motion";

import type { Mood, PresetId } from "@/features/companion/presets";

const ORIGIN = { transformBox: "view-box" as const, transformOrigin: "100px 100px" };

function bodyAnimate(mood: Mood) {
  switch (mood) {
    case "working":
      return { scale: [1, 1.05, 0.99, 1.03, 1], rotate: [0, 2, -2, 1, 0] };
    case "thinking":
      return { scale: [1, 0.97, 1], rotate: [-3, 3, -3] };
    case "verifying":
      return { scale: [1, 1.05, 1, 1.05, 1] };
    case "error":
      return { rotate: [0, -8, 8, -5, 0] };
    case "done":
      return { scale: [1, 1.12, 1], y: [0, -8, 0] };
    case "approval":
      return { scale: [1, 1.04, 1] };
    case "talking":
      return { scale: [1, 1.02, 1] };
    default:
      return { scale: [1, 1.03, 1] };
  }
}

function bodyTransition(mood: Mood) {
  if (mood === "working") return { duration: 1.15, repeat: Infinity, ease: "easeInOut" as const };
  if (mood === "thinking") return { duration: 1.8, repeat: Infinity, ease: "easeInOut" as const };
  if (mood === "done") return { duration: 0.7, repeat: 0, ease: "easeOut" as const };
  if (mood === "error") return { duration: 0.9, repeat: 0, ease: "easeInOut" as const };
  return { duration: 2.8, repeat: Infinity, ease: "easeInOut" as const };
}

type EyeShape = "dot" | "slot" | "arc";

function Eye({
  x,
  y,
  shape,
  r,
  blink,
  delay = 0,
}: {
  x: number;
  y: number;
  shape: EyeShape;
  r: number;
  blink: boolean;
  delay?: number;
}) {
  // A slow, sleepy blink: stay open ~4.6s, droop shut over ~0.5s, rest, open
  // again over ~0.5s. The slight left/right stagger keeps it from looking like
  // a mechanical synchronized wink.
  const blinkProps = blink
    ? {
        animate: { scaleY: [1, 1, 0.08, 0.08, 1, 1] },
        transition: {
          duration: 6.4,
          repeat: Infinity,
          times: [0, 0.72, 0.8, 0.84, 0.92, 1],
          ease: "easeInOut" as const,
          delay,
        },
      }
    : { animate: { scaleY: 1 } };

  return (
    <motion.g
      className="presence-eye"
      style={{ transformBox: "view-box", transformOrigin: `${x}px ${y}px` }}
      {...blinkProps}
    >
      {shape === "dot" && <circle cx={x} cy={y} r={r} fill="white" />}
      {shape === "slot" && (
        <rect x={x - r * 0.8} y={y - r * 1.1} width={r * 1.6} height={r * 2.2} rx={4} fill="white" />
      )}
      {shape === "arc" && (
        <path
          d={`M${x - r} ${y + 2} Q${x} ${y - r} ${x + r} ${y + 2}`}
          fill="none"
          stroke="white"
          strokeWidth={5}
          strokeLinecap="round"
        />
      )}
    </motion.g>
  );
}

function Eyes({
  left,
  right,
  y,
  shape,
  blink,
  mood,
}: {
  left: number;
  right: number;
  y: number;
  shape: EyeShape;
  blink: boolean;
  mood: Mood;
}) {
  if (mood === "error") {
    return (
      <g stroke="white" strokeWidth={5} strokeLinecap="round">
        <path d={`M${left - 7} ${y - 7} L${left + 7} ${y + 7}`} />
        <path d={`M${left + 7} ${y - 7} L${left - 7} ${y + 7}`} />
        <path d={`M${right - 7} ${y - 7} L${right + 7} ${y + 7}`} />
        <path d={`M${right + 7} ${y - 7} L${right - 7} ${y + 7}`} />
      </g>
    );
  }
  if (mood === "done") {
    return (
      <g stroke="white" strokeWidth={5} strokeLinecap="round" fill="none">
        <path d={`M${left - 8} ${y + 3} Q${left} ${y - 8} ${left + 8} ${y + 3}`} />
        <path d={`M${right - 8} ${y + 3} Q${right} ${y - 8} ${right + 8} ${y + 3}`} />
      </g>
    );
  }
  const lift = mood === "thinking" ? -3 : 0;
  return (
    <>
      <Eye x={left} y={y + lift} shape={shape} r={7} blink={blink} />
      <Eye x={right} y={y + lift} shape={shape} r={7} blink={blink} delay={0.14} />
    </>
  );
}

type MouthKind = "line" | "oval" | "cat" | "bars";

function Mouth({
  kind,
  cx,
  cy,
  talking,
}: {
  kind: MouthKind;
  cx: number;
  cy: number;
  talking: boolean;
}) {
  const loop = talking
    ? { animate: { scaleY: [1, 1.9, 1] }, transition: { duration: 0.34, repeat: Infinity } }
    : { animate: { scaleY: 1 } };

  return (
    <motion.g
      style={{ transformBox: "view-box", transformOrigin: `${cx}px ${cy}px` }}
      {...loop}
    >
      {kind === "line" && (
        <path
          d={`M${cx - 10} ${cy} Q${cx} ${cy + 6} ${cx + 10} ${cy}`}
          fill="none"
          stroke="white"
          strokeWidth={4.5}
          strokeLinecap="round"
        />
      )}
      {kind === "oval" && <ellipse cx={cx} cy={cy} rx={7} ry={6} fill="white" />}
      {kind === "cat" && (
        <g stroke="white" strokeWidth={4} strokeLinecap="round" fill="none">
          <path d={`M${cx} ${cy} q-5 6 -10 0`} />
          <path d={`M${cx} ${cy} q5 6 10 0`} />
        </g>
      )}
      {kind === "bars" && (
        <g fill="white">
          <rect x={cx - 16} y={cy - 2} width={9} height={4} rx={2} />
          <rect x={cx - 4.5} y={cy - 2} width={9} height={4} rx={2} />
          <rect x={cx + 7} y={cy - 2} width={9} height={4} rx={2} />
        </g>
      )}
    </motion.g>
  );
}

export function PresencePreset({
  preset,
  mood,
}: {
  preset: PresetId;
  mood: Mood;
}) {
  const blink = mood !== "working";
  const talking = mood === "talking";

  return (
    <svg viewBox="0 0 200 200" className="h-24 w-24 overflow-visible" aria-hidden="true">
      <motion.g
        style={ORIGIN}
        animate={bodyAnimate(mood)}
        transition={bodyTransition(mood)}
      >
        {preset === "blob" && (
          <>
            <path
              d="M76 26H124Q174 26 174 76V124Q174 174 124 174H76Q26 174 26 124V76Q26 26 76 26Z"
              fill="black"
              stroke="white"
              strokeWidth={6}
              strokeLinejoin="round"
            />
            <Eyes left={78} right={122} y={96} shape="dot" blink={blink} mood={mood} />
            <Mouth kind="line" cx={100} cy={128} talking={talking} />
          </>
        )}

        {preset === "cat" && (
          <>
            <path
              d="M54 66 44 20l44 22Z"
              fill="black"
              stroke="white"
              strokeWidth={6}
              strokeLinejoin="round"
            />
            <path
              d="M146 66 156 20l-44 22Z"
              fill="black"
              stroke="white"
              strokeWidth={6}
              strokeLinejoin="round"
            />
            <path
              d="M100 36c36 0 62 26 62 62s-26 62-62 62-62-26-62-62 26-62 62-62Z"
              fill="black"
              stroke="white"
              strokeWidth={6}
            />
            <Eyes left={80} right={120} y={92} shape="dot" blink={blink} mood={mood} />
            <path d="M94 112h12l-6 7Z" fill="white" />
            <Mouth kind="cat" cx={100} cy={118} talking={talking} />
            <g stroke="white" strokeWidth={3.5} strokeLinecap="round" opacity={0.75}>
              <path d="M62 108 30 102" />
              <path d="M62 118 30 120" />
              <path d="M138 108 170 102" />
              <path d="M138 118 170 120" />
            </g>
          </>
        )}

        {preset === "ghost" && (
          <>
            <path
              d="M42 156V98a58 58 0 0 1 116 0v58q-14.5 8-29 0t-29 0-29 0-29 0Z"
              fill="black"
              stroke="white"
              strokeWidth={6}
              strokeLinejoin="round"
            />
            <Eyes left={80} right={120} y={94} shape="dot" blink={blink} mood={mood} />
            <Mouth kind="oval" cx={100} cy={122} talking={talking} />
          </>
        )}

        {preset === "robot" && (
          <>
            <motion.g
              style={{ transformBox: "view-box", transformOrigin: "100px 26px" }}
              animate={
                mood === "working" || mood === "thinking"
                  ? { opacity: [1, 0.3, 1] }
                  : { opacity: 1 }
              }
              transition={{ duration: 1.2, repeat: Infinity }}
            >
              <path d="M100 52V30" stroke="white" strokeWidth={5} strokeLinecap="round" />
              <circle cx={100} cy={24} r={7} fill="white" />
            </motion.g>
            <rect
              x={38}
              y={52}
              width={124}
              height={108}
              rx={20}
              fill="black"
              stroke="white"
              strokeWidth={6}
            />
            <Eyes left={76} right={124} y={92} shape="slot" blink={blink} mood={mood} />
            <Mouth kind="bars" cx={100} cy={128} talking={talking} />
            <g stroke="white" strokeWidth={4} strokeLinecap="round" opacity={0.6}>
              <path d="M52 76h14" />
              <path d="M52 88h14" />
              <path d="M148 76h-14" />
              <path d="M148 88h-14" />
            </g>
          </>
        )}
      </motion.g>
    </svg>
  );
}
