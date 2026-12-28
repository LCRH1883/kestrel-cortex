import type { Anchor } from "../pdf/types";
import type { ReaderModel, SectionBlock } from "./types";

const sheets = new Set(["xlsx", "csv", "ods"]);
const sections = new Set(["docx", "email", "html", "markdown", "rtf", "odt"]);

export type SheetPin = { anchor: number } | { row: number };
export type ReaderPin = SheetPin | { reading: number };

export function pinsReading(kind?: string) {
  return !!kind && (sheets.has(kind) || sections.has(kind));
}

export function readerPin(kind?: string, anchor?: number, row?: number, reading?: number): ReaderPin | undefined {
  if (reading) return { reading };
  // Embedded viewers can know only the stored "other" kind until the first response.
  if (anchor && (kind === "other" || pinsReading(kind))) return { anchor };
  if (row && (kind === "other" || sheets.has(kind ?? ""))) return { row };
  return undefined;
}

/** A temporary highlight is never a saved anchor or a selection for a new citation. */
interface SectionMatch {
  id: string;
  segments: { block_id: number; start: number; end: number }[];
  locator: { kind: "section"; page_hint: number | null };
  alignment?: undefined;
}

export type TextFocus = Pick<Anchor, "id" | "alignment" | "segments"> | SectionMatch;

type SearchReading = Pick<ReaderModel, "kind" | "reader_kind" | "historical"> & {
  run: { id: number } | null;
  blocks: Pick<SectionBlock, "id" | "text" | "page_hint">[];
};

/** Only highlight a result in the authorized reading already in the viewer. */
export function sectionMatch(model?: SearchReading, hit?: string): SectionMatch | undefined {
  if (!model?.run || model.historical || !hit || !sections.has(model.reader_kind ?? model.kind)) return;
  if (!/^[1-9]\d{0,15}\.[1-9]\d{0,15}\.(?:0|[1-9]\d{0,15})\.[1-9]\d{0,15}$/.test(hit)) return;
  const fields = hit.split(".").map(Number);
  const [run, blockId, start, end] = fields;
  if (!fields.every(Number.isSafeInteger) || run !== model.run.id || start >= end) return;
  const block = model.blocks.find((b) => b.id === blockId);
  if (!block || end > block.text.length || end > Array.from(block.text).length) return;
  return { id: hit, segments: [{ block_id: blockId, start, end }], locator: { kind: "section", page_hint: block.page_hint } };
}

/** A Word or email section has exact text offsets, but no coordinates on its fixed PDF. */
export function opensText(kind?: string, focus?: Pick<Anchor, "id" | "locator"> | SectionMatch, pdfFor?: number | string) {
  return (kind === "docx" || kind === "email") && focus?.locator?.kind === "section" && pdfFor !== focus.id;
}
