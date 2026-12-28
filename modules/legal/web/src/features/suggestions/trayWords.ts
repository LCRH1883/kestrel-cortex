/**
 * CF7: the AI tab's "Waiting for you" tray: which rows show and the quote check chip on each. Pure, for node --test.
 */
import type { SuggestionRow } from "./suggestionWords.ts";

export const TRAY_SHOWN = 5;

/** The newest waiting rows first, at most ``limit``, and how many more wait. */
export function trayRows(rows: SuggestionRow[], limit = TRAY_SHOWN): { shown: SuggestionRow[]; more: number } {
  const waiting = rows
    .filter((r) => r.status === "suggested")
    .sort((a, b) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0));
  return { shown: waiting.slice(0, limit), more: Math.max(0, waiting.length - limit) };
}

/** The quote check states of an AI proposal's sources ([] for rows without checked quotes). */
export function trayQuoteStates(r: SuggestionRow): string[] {
  const item = r.item as { citations?: { quote_check?: string }[] } | undefined;
  if (r.source !== "proposal" || !Array.isArray(item?.citations)) return [];
  return item.citations.map((c) => c.quote_check).filter((s): s is string => !!s);
}

/** True when any of those quotes was compared with text read from a scan. */
export function trayFromScan(r: SuggestionRow): boolean {
  const item = r.item as { citations?: { scan?: boolean }[] } | undefined;
  return r.source === "proposal" && Array.isArray(item?.citations) && item.citations.some((c) => c.scan);
}

/** Under a suggested date's title: its date and the words it came from. Titles come from a short list, so they repeat. */
export const trayLine = (r: SuggestionRow) =>
  r.source === "proposal" && (r.item as { kind?: string } | undefined)?.kind === "deadline" ? r.summary : "";
