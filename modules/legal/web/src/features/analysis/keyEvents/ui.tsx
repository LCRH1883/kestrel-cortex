import type { Priority } from "../insights/types";
import { PRIORITY_TEXT } from "./api";
import "./keyEvents.css";

/** The user's priority: a shaped mark plus words (diamond high, filled medium, ring low, dashed deferred, slash not material). */
export function PriorityMark({ priority, short }: { priority: Priority | null | undefined; short?: boolean }) {
  if (!priority) return <span className="ke-prio ke-prio-none">Not reviewed</span>;
  const t = PRIORITY_TEXT[priority];
  return (
    <span className={`ke-prio ke-prio-${priority}`}>
      <span className={`ke-mark ke-mark-${priority}`} aria-hidden />
      <span>{short ? t.short : t.label}</span>
    </span>
  );
}

/** An in-app href from the server ("/c/C1/analysis/…") as a router path. */
export function appPath(href: string) {
  const url = new URL(href, window.location.origin);
  return `${url.pathname}${url.search}${url.hash}`;
}
