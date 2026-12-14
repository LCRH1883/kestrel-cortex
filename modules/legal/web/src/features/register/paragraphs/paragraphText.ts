import type { RegisterParagraphRow } from "../types";

/** Code-point length of text[0:utf16Offset]: the server counts characters, the browser counts UTF-16 units. */
export function codePoints(text: string, utf16Offset: number): number {
  return Array.from(text.slice(0, utf16Offset)).length;
}

/** The number a printed label starts with ("10" → 10, "8A" → 8), or null. */
export function leadingNumber(label: string | null | undefined): number | null {
  const m = (label ?? "").match(/^\s*(\d+)/);
  return m ? Number(m[1]) : null;
}

export function pageText(p: RegisterParagraphRow): string {
  if (!p.page) return "";
  return p.page_end && p.page_end !== p.page ? `pp. ${p.page}–${p.page_end}` : `page ${p.page}`;
}

/**
 * Where the PDF's printed numbering jumps after a main paragraph (¶1 then ¶10): the missing numbers
 * are probably still inside it. Keyed by paragraph id → [first missing, last missing].
 */
export function numberingGaps(paragraphs: RegisterParagraphRow[]): Map<number, [number, number]> {
  const gaps = new Map<number, [number, number]>();
  let prev: RegisterParagraphRow | null = null;
  for (const p of paragraphs) {
    if (p.kind !== "paragraph" || p.level !== 0) continue;
    if (prev && prev.part === p.part) {
      const from = leadingNumber(prev.source_label) ?? leadingNumber(prev.label);
      const to = leadingNumber(p.source_label);
      if (from != null && to != null && to > from + 1) gaps.set(prev.id, [from + 1, to - 1]);
    }
    prev = p;
  }
  return gaps;
}

/** True when this main paragraph follows sub-paragraphs: numbering returns to the main sequence here. */
export function returnsToMain(paragraphs: RegisterParagraphRow[], index: number): boolean {
  const p = paragraphs[index];
  if (p.kind !== "paragraph" || p.level !== 0) return false;
  for (let i = index - 1; i >= 0; i--) {
    const q = paragraphs[i];
    if (q.part !== p.part) return false;
    if (q.kind === "paragraph") return q.level > 0;
  }
  return false;
}

/** True when the printed label differs from the working one ("10" vs "3"), not just by the parent's prefix ("(a)" vs "5(a)"). */
export function printedDiffers(p: RegisterParagraphRow): boolean {
  if (!p.source_label || p.source_label === p.label) return false;
  return !(p.level > 0 && p.label.endsWith(p.source_label));
}

/**
 * Code-point offsets where a new line starts a new sentence: the line before ends with . : ; ! or ?
 * and this one starts with a capital, a digit or an opening bracket. When OCR loses list numbers,
 * each lost paragraph usually starts exactly there, while wrapped lines ("…laws of British / Columbia.") don't.
 */
export function sentenceBreaks(text: string): number[] {
  const out: number[] = [];
  const lines = text.split("\n");
  let pos = 0;
  for (let i = 0; i < lines.length; i++) {
    const start = pos;
    pos += lines[i].length + 1;
    if (i === 0 || !lines[i].trim()) continue;
    const prev = lines[i - 1].trim();
    if (/[.:;!?]["'”’)\]]*$/.test(prev) && /^\s*[A-Z0-9(“"'‘]/.test(lines[i])) {
      out.push(codePoints(text, start + (lines[i].length - lines[i].trimStart().length)));
    }
  }
  return out;
}

/** Runs of consecutive paragraphs that share a Part, in document order. */
export function partRuns(paragraphs: RegisterParagraphRow[]): { part: string; rows: RegisterParagraphRow[] }[] {
  const runs: { part: string; rows: RegisterParagraphRow[] }[] = [];
  for (const p of paragraphs) {
    const last = runs[runs.length - 1];
    if (last && last.part === p.part) last.rows.push(p);
    else runs.push({ part: p.part, rows: [p] });
  }
  return runs;
}

/** Caret position (UTF-16) inside `el` at a screen point, when the point is over its text. */
export function caretOffsetAt(el: HTMLElement, x: number, y: number): number | null {
  const doc = el.ownerDocument as Document & {
    caretPositionFromPoint?: (x: number, y: number) => { offsetNode: Node; offset: number } | null;
    caretRangeFromPoint?: (x: number, y: number) => Range | null;
  };
  let node: Node | null = null;
  let offset = 0;
  const pos = doc.caretPositionFromPoint?.(x, y);
  if (pos) {
    node = pos.offsetNode;
    offset = pos.offset;
  } else {
    const range = doc.caretRangeFromPoint?.(x, y);
    if (range) {
      node = range.startContainer;
      offset = range.startOffset;
    }
  }
  if (!node || !el.contains(node)) return null;
  return textOffsetWithin(el, node, offset);
}

/** The selected range inside `el` as UTF-16 offsets into its text, when the selection is inside it. */
export function selectionWithin(el: HTMLElement): [number, number] | null {
  const sel = el.ownerDocument.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const r = sel.getRangeAt(0);
  if (!el.contains(r.startContainer) || !el.contains(r.endContainer)) return null;
  return [textOffsetWithin(el, r.startContainer, r.startOffset), textOffsetWithin(el, r.endContainer, r.endOffset)];
}

function textOffsetWithin(el: HTMLElement, node: Node, offset: number): number {
  const range = el.ownerDocument.createRange();
  range.selectNodeContents(el);
  range.setEnd(node, offset);
  return range.toString().length;
}

/** Non-space characters of `text` with the code-point offset each came from. */
function squeeze(text: string): { chars: string[]; at: number[] } {
  const chars: string[] = [];
  const at: number[] = [];
  Array.from(text).forEach((ch, i) => {
    if (!/\s/u.test(ch)) {
      chars.push(ch);
      at.push(i);
    }
  });
  return { chars, at };
}

/** Code-point [start, end) of `needle` inside `hay`, ignoring whitespace differences; null if absent. */
export function findLoose(hay: string, needle: string): [number, number] | null {
  const h = squeeze(hay);
  const n = squeeze(needle).chars;
  if (!n.length) return null;
  outer: for (let i = 0; i + n.length <= h.chars.length; i++) {
    for (let j = 0; j < n.length; j++) if (h.chars[i + j] !== n[j]) continue outer;
    return [h.at[i], h.at[i + n.length - 1] + 1];
  }
  return null;
}

/** Only spaces and punctuation, nothing worth a paragraph of its own. */
const TRIVIAL = /^[\s\p{P}]*$/u;

export type SelectionPlacement =
  /** `piece`: which piece of the split is the selection (0 when it was the paragraph's start). */
  | { kind: "split"; paragraph: RegisterParagraphRow; offsets: number[]; piece: number }
  | { kind: "same"; paragraph: RegisterParagraphRow }
  | { kind: "new" };

/**
 * What "Add as paragraph" should do with text selected in the PDF. Text that is already inside a
 * paragraph splits that paragraph so the selection becomes its own paragraph, in place; text that
 * is the whole paragraph changes nothing; anything else is added as a new paragraph. Paragraphs on
 * the selection's page are tried first.
 */
export function placeSelection(paragraphs: RegisterParagraphRow[], text: string, page: number | null): SelectionPlacement {
  const onPage = (p: RegisterParagraphRow) => page != null && p.page != null && p.page <= page && page <= (p.page_end ?? p.page);
  const ordered = [...paragraphs.filter(onPage), ...paragraphs.filter((p) => !onPage(p))];
  for (const p of ordered) {
    if (p.kind === "heading") continue;
    const hit = findLoose(p.text, text);
    if (!hit) continue;
    const chars = Array.from(p.text);
    const [start, end] = hit;
    const offsets: number[] = [];
    if (!TRIVIAL.test(chars.slice(0, start).join(""))) offsets.push(start);
    if (!TRIVIAL.test(chars.slice(end).join(""))) offsets.push(end);
    if (!offsets.length) return { kind: "same", paragraph: p };
    return { kind: "split", paragraph: p, offsets, piece: offsets[0] === start ? 1 : 0 };
  }
  return { kind: "new" };
}
