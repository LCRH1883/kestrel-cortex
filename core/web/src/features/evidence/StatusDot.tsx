import type { ReactNode } from "react";
import "./dense.css";

/**
 * Status as a shaped 12px mark plus text (shell.css "marks"): tick circle = ok, triangle = warn,
 * octagon = error, ring arc = running, dashed ring = pending, lock = privileged ("not for court").
 * Colour backs the shape up; it is never the only signal.
 */
export type Tone = "ok" | "warn" | "err" | "neutral" | "privileged" | "running" | "pending";

export const TONE_COLOR: Record<Tone, string> = {
  ok: "var(--c-ok)",
  warn: "var(--c-warn)",
  err: "var(--c-error)",
  neutral: "var(--c-text-3)",
  privileged: "var(--c-privileged)",
  running: "var(--c-accent)",
  pending: "var(--c-text-3)",
};

/** The shell.css class that gives each tone its shape. Neutral stays a plain grey dot. */
export const TONE_CLASS: Record<Tone, string> = {
  ok: "m-ok",
  warn: "m-warn",
  err: "m-err",
  neutral: "",
  privileged: "m-privileged",
  running: "m-running",
  pending: "m-pending",
};

export function StatusDot({
  tone,
  children,
  title,
  className,
}: {
  tone: Tone;
  children?: ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <span className={`status-dot${className ? ` ${className}` : ""}`} title={title}>
      <span className={`dot ${TONE_CLASS[tone]}`} aria-hidden />
      {children != null && <span className="status-dot__text">{children}</span>}
    </span>
  );
}

/** Direction of a passage's link to an allegation: + supports, − contradicts, ring = context. */
export const DIRECTION_COLOR: Record<string, string> = {
  supports: "var(--c-supports)",
  contradicts: "var(--c-contradicts)",
  context: "var(--c-text-3)",
};

export function DirectionDot({ direction, label }: { direction: string; label?: string }) {
  return (
    <span
      className={`dot d-${DIRECTION_COLOR[direction] ? direction : "context"}`}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    />
  );
}
