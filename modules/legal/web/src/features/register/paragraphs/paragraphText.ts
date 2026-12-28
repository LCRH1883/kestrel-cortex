import type { ParagraphMarks, RegisterParagraphRow } from "../types";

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

export interface MarkedPiece {
  text: string;
  struck: boolean;
  underlined: boolean;
}

/** The text cut into runs that are struck out, underlined, both or neither, in order. */
export function markedPieces(text: string, marks: ParagraphMarks | null | undefined): MarkedPiece[] {
  if (!marks || (!marks.struck.length && !marks.underlined.length)) return [{ text, struck: false, underlined: false }];
  const chars = Array.from(text); // the ranges count characters, not UTF-16 units
  const inside = (ranges: [number, number][], i: number) => ranges.some(([a, b]) => a <= i && i < b);
  const pieces: MarkedPiece[] = [];
  chars.forEach((ch, i) => {
    const struck = inside(marks.struck, i);
    const underlined = inside(marks.underlined, i);
    const last = pieces[pieces.length - 1];
    if (last && last.struck === struck && last.underlined === underlined) last.text += ch;
    else pieces.push({ text: ch, struck, underlined });
  });
  return pieces;
}

/** How an amended paragraph is read: with its strike-outs and underlines, as it now stands, or as it stood before. */
export type MarksView = "shown" | "now" | "before";

/** A paragraph the amendment struck out whole. The PDF prints it after the paragraph it was read into. */
export interface RemovedParagraph {
  label: string;
  text: string;
  /** Where it sits in that paragraph's text, in characters. */
  range: [number, number];
}

const NUMBERED_LINE = /^\s*(\d{1,3})\s?\.(?:\s+|$)/;

/**
 * Paragraphs struck out whole at the end of a paragraph's text: every character of those lines is struck
 * and the first one starts with a paragraph number ("4. The Defendant gave …"). `end` is where the
 * paragraph's own wording stops.
 */
export function struckTail(text: string, marks: ParagraphMarks | null | undefined): { end: number; removed: RemovedParagraph[] } {
  const chars = Array.from(text);
  const none = { end: chars.length, removed: [] };
  if (!marks?.struck.length) return none;
  const struck = (i: number) => marks.struck.some(([a, b]) => a <= i && i < b);
  const lines: { start: number; end: number }[] = [];
  let start = 0;
  chars.forEach((ch, i) => {
    if (ch === "\n") {
      lines.push({ start, end: i });
      start = i + 1;
    }
  });
  lines.push({ start, end: chars.length });
  const gone = (l: { start: number; end: number }) => {
    let any = false;
    for (let i = l.start; i < l.end; i++) {
      if (/\s/u.test(chars[i])) continue;
      if (!struck(i)) return false;
      any = true;
    }
    return any;
  };
  let first = lines.length;
  while (first > 1 && gone(lines[first - 1])) first--;
  const lineText = (l: { start: number; end: number }) => chars.slice(l.start, l.end).join("");
  while (first < lines.length && !NUMBERED_LINE.test(lineText(lines[first]))) first++;
  if (first >= lines.length) return none;
  const removed: RemovedParagraph[] = [];
  for (let i = first; i < lines.length; i++) {
    const line = lineText(lines[i]);
    const m = NUMBERED_LINE.exec(line);
    if (m) removed.push({ label: m[1], text: line.slice(m[0].length).trim(), range: [lines[i].start, lines[i].end] });
    else {
      const last = removed[removed.length - 1];
      last.text = `${last.text} ${line.trim()}`.trim();
      last.range = [last.range[0], lines[i].end];
    }
  }
  return { end: lines[first].start > 0 ? lines[first].start - 1 : 0, removed };
}

export interface ParagraphView {
  /** What to draw, in order. */
  pieces: MarkedPiece[];
  /** at[i]: where the i-th drawn character sits in the paragraph's text; one more entry for the end. */
  at: number[];
  removed: RemovedParagraph[];
  /** Nothing of the paragraph's own wording is drawn in this view. */
  empty: boolean;
}

/**
 * A paragraph's own wording in a view. "shown" keeps every word with its marks; "now" leaves out what was
 * struck; "before" leaves out what was added. Paragraphs struck out whole after it are returned apart.
 */
export function paragraphView(text: string, marks: ParagraphMarks | null | undefined, view: MarksView = "shown"): ParagraphView {
  const { end, removed } = struckTail(text, marks);
  const chars = Array.from(text).slice(0, end);
  const inside = (ranges: [number, number][] | undefined, i: number) => !!ranges?.some(([a, b]) => a <= i && i < b);
  const pieces: MarkedPiece[] = [];
  const at: number[] = [];
  let lastChar = "";
  chars.forEach((ch, i) => {
    const struck = inside(marks?.struck, i);
    const underlined = inside(marks?.underlined, i);
    if (ch !== "\n" && view === "now" && struck) return;
    if (ch !== "\n" && view === "before" && underlined && !struck) return;
    // Taking a word out leaves the spaces on both sides of it: keep one.
    if (view !== "shown" && /[ \t]/.test(ch) && (lastChar === "" || /\s/.test(lastChar))) return;
    const piece = view === "shown" ? { struck, underlined } : { struck: false, underlined: false };
    const last = pieces[pieces.length - 1];
    if (last && last.struck === piece.struck && last.underlined === piece.underlined) last.text += ch;
    else pieces.push({ text: ch, ...piece });
    at.push(i);
    lastChar = ch;
  });
  const empty = !pieces.some((p) => p.text.trim());
  at.push(at.length ? at[at.length - 1] + 1 : 0);
  return { pieces: pieces.length ? pieces : [{ text: "", struck: false, underlined: false }], at, removed, empty };
}

/** A selection is located in the printed text, but Copy and Use as read the displayed characters. */
export function visibleWords(p: RegisterParagraphRow, view: MarksView, selection?: [number, number]): string {
  if (!selection && view !== "before" && p.corrected_text) return p.corrected_text;
  const { pieces, at } = paragraphView(p.text, p.marks, view);
  const text = pieces.map((piece) => piece.text).join("");
  if (!selection) return text;
  const [a, b] = selection;
  return Array.from(text).filter((_, i) => at[i] >= a && at[i] < b).join("");
}

/** Text to use when creating a new allegation, independent of the reader's display setting. */
export function allegationWords(p: RegisterParagraphRow): string {
  if (p.left_out || p.kind !== "paragraph") return "";
  if (!p.marks?.struck.length) return (p.corrected_text || p.text).trim();
  return visibleWords(p, "now").trim();
}

/** "New", "Reworded" or "Renumbered" for a paragraph the amendment touched; "" otherwise. */
export function amendedWord(p: Pick<RegisterParagraphRow, "text" | "marks">): string {
  const marks = p.marks;
  if (!marks) return "";
  const { pieces } = paragraphView(p.text, marks);
  const worded = pieces.filter((x) => x.text.trim());
  if (worded.length && worded.every((x) => x.underlined && !x.struck)) return "New";
  if (worded.some((x) => x.struck || x.underlined)) return "Reworded";
  return marks.old_label || marks.label_added ? "Renumbered" : "";
}
