/** Small wording helpers for one suggestion (SuggestionPane.tsx and its edit form). */
import type { SuggestionCitation } from "./types.ts";

export const ROLE_LABEL: Record<SuggestionCitation["role"], string> = {
  supports: "Supports",
  challenges: "Challenges",
  describes: "Describes",
  context: "Context",
};

/** A payload value as text to edit: objects as JSON. */
export function toText(v: unknown): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "object") return JSON.stringify(v, null, 2);
  return String(v);
}

/** "relation_type" → "Relation type". */
export function label(field: string) {
  const s = field.replace(/_/g, " ");
  return s[0].toUpperCase() + s.slice(1);
}

export function statusWord(s: string) {
  return (
    { proposed: "proposed", accepted: "accepted", rejected: "rejected", needs_sources: "needs more sources", unresolved: "unresolved" }[
      s
    ] ?? s
  );
}
