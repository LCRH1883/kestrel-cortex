// The "Paragraph" box of the citation picker: what was typed, and which saved pinpoint already says it. No screen in here.
import type { CiteSearchRow } from "./citeApi";

export interface Paragraphs { start: string; end: string }

const NUMBER = "(?:\\d{1,5}(?:\\.\\d{1,3}|[A-Za-z])?|[ivxlcIVXLC]{1,8})";
const TYPED = new RegExp(`^(?:paras?\\.?\\s*|¶+\\s*)?(${NUMBER})(?:\\s*[-–—]\\s*(${NUMBER}))?$`, "i");

/** "15", "15–17", "para 15": the numbers. null when it is not a paragraph; undefined when the box is empty. */
export function readParagraphs(typed: string): Paragraphs | null | undefined {
  const s = typed.trim();
  if (!s) return undefined;
  const m = TYPED.exec(s);
  if (!m) return null;
  const start = m[1], end = m[2] && m[2] !== m[1] ? m[2] : "";
  if (/^\d+$/.test(start) && /^\d+$/.test(end) && Number(end) < Number(start)) return null;
  return { start, end };
}

/** The saved pinpoint on exactly these paragraphs, which is then cited instead of the bare number. */
export function savedPinpoint(rows: CiteSearchRow[], authority: number | null | undefined, p: Paragraphs): CiteSearchRow | undefined {
  return rows.find((r) => r.authority_id === authority && !!r.pinpoint_id && r.pin_kind === "para" && r.pin_start === p.start
    && (r.pin_end === r.pin_start ? "" : r.pin_end ?? "") === p.end);
}
