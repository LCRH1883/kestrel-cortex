import { paragraphEdits, type ParagraphEditCall } from "../api";
import type { ParagraphEditResponse, RegisterParagraphRow } from "../types";
import { placeSelection } from "./paragraphText";

/** Text selected in the PDF, as the reader hands it over. */
export interface PdfSelection {
  page: number;
  text: string;
  start: number;
  anchorId: number | null;
}

/**
 * Make a PDF selection a paragraph of the pleading. Text already inside a paragraph splits that
 * paragraph in place; text that is a whole paragraph changes nothing; anything else is added by its
 * position in the PDF. Returns what to tell the user, or null when the edit failed (already reported).
 */
export async function addSelectionAsParagraph(
  paragraphs: RegisterParagraphRow[],
  sel: PdfSelection,
  send: (call: ParagraphEditCall) => Promise<ParagraphEditResponse | null>,
): Promise<{ ok: boolean; text: string } | null> {
  const place = placeSelection(paragraphs, sel.text, sel.page);
  if (place.kind === "same") return { ok: false, text: `That is already ¶ ${place.paragraph.label}.` };
  if (place.kind === "split") {
    const res = await send(paragraphEdits.split(place.paragraph.id, place.offsets));
    if (!res) return null;
    const i = res.paragraphs.findIndex((p) => p.id === place.paragraph.id);
    const made = res.paragraphs[i + place.piece];
    return { ok: true, text: `Split ¶ ${res.paragraphs[i]?.label ?? place.paragraph.label}: the selected text is now ¶ ${made?.label ?? "?"}.` };
  }
  const res = await send(
    paragraphEdits.add({ text: sel.text, page: sel.page, offset: sel.start, anchor_id: sel.anchorId, parse_label: true }),
  );
  if (!res) return null;
  const added = res.paragraphs.find((p) => !paragraphs.some((q) => q.id === p.id));
  return { ok: true, text: `Added ¶ ${added?.label ?? "?"}${added?.part ? ` in ${added.part}` : ""}, placed by its position in the PDF.` };
}
