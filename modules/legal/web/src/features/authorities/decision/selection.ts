// The words a person selected in the decision, read from the text itself: never margin numbers or page labels.
import { joinWords, type Words } from "./decisionKeys";

export interface WordsAt { from_part: number; from_offset: number; to_part: number; to_offset: number }

export interface Selected {
  words: string;
  /** Keys of the first and last paragraph the words are in. */
  from: string;
  to: string;
  /** The exact place in the saved text: which part of the first and last paragraph, and how far into it (UTF-16). */
  at: WordsAt;
  /** Where the last line of the selection is, relative to `root`. */
  left: number;
  bottom: number;
}

/** Each word stands in a [data-part] element inside its paragraph's [data-key] element. */
export function selectedIn(root: HTMLElement): Selected | null {
  const sel = window.getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
  const range = sel.getRangeAt(0);
  if (!range.intersectsNode(root)) return null;
  const found: (Words & { part: number; start: number })[] = [];
  for (const part of root.querySelectorAll<HTMLElement>("[data-part]")) {
    if (!range.intersectsNode(part)) continue;
    const mine = document.createRange();
    mine.selectNodeContents(part);
    if (range.compareBoundaryPoints(Range.START_TO_START, mine) > 0) mine.setStart(range.startContainer, range.startOffset);
    if (range.compareBoundaryPoints(Range.END_TO_END, mine) < 0) mine.setEnd(range.endContainer, range.endOffset);
    const text = mine.toString();
    const key = part.closest<HTMLElement>("[data-key]")?.dataset.key;
    if (!key || !text.trim()) continue;
    const before = document.createRange();
    before.selectNodeContents(part);
    before.setEnd(mine.startContainer, mine.startOffset);
    found.push({ key, text, lines: "lines" in part.dataset, part: Number(part.dataset.part), start: before.toString().length });
  }
  const words = joinWords(found);
  if (!words) return null;
  const first = found[0], end = found[found.length - 1];
  const at = { from_part: first.part, from_offset: first.start, to_part: end.part, to_offset: end.start + end.text.length };
  const box = root.getBoundingClientRect(), rects = range.getClientRects(), last = rects[rects.length - 1] ?? range.getBoundingClientRect();
  return { words, at, from: first.key, to: end.key, left: last.left - box.left, bottom: last.bottom - box.top };
}
