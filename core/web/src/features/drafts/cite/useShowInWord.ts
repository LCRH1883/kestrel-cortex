import { App } from "antd";
import { useRef, type RefObject } from "react";
import type { SuperDoc } from "superdoc";
import { occurrence, type CitationRow } from "./citationWords";

const SETTLE_MS = 1500; // the editor searches in the background; "nothing yet" is not "nothing"
const LONGEST = 80; // characters searched for: the start is enough to find the place

/** "Show in draft" for Word: opens Quick view when the file is not open yet, then goes to the words and marks them. */
export function useShowInWord(editor: RefObject<SuperDoc | null>, isOpen: () => boolean, openView: () => void) {
  const { message } = App.useApp();
  const waiting = useRef<{ row: CitationRow; rows: CitationRow[] } | null>(null);

  async function find() {
    const wanted = waiting.current;
    if (!wanted || !editor.current) return;
    waiting.current = null;
    const { row, rows } = wanted;
    const start = (text: string) => text.replace(/…$/, "").slice(0, LONGEST).trim();
    if (await goTo(editor.current, start(row.find), occurrence(rows, row))) return;
    if (await goTo(editor.current, start(row.paragraph_text), 0)) return;
    message.info("These words are not in the draft as it is now.");
  }

  return {
    show(row: CitationRow, rows: CitationRow[]) {
      waiting.current = { row, rows };
      if (isOpen()) void find();
      else openView();
    },
    /** The file is on screen. */
    opened: () => void find(),
  };
}

/** Go to the nth place where the words stand; false when they are not there. */
async function goTo(editor: SuperDoc, words: string, nth: number): Promise<boolean> {
  if (!words) return false;
  const { search } = editor.ui;
  search.open();
  const total = await new Promise<number>((resolve) => {
    let stop = () => {};
    const end = (n: number) => { clearTimeout(timer); stop(); resolve(n); };
    const timer = setTimeout(() => end(search.getSnapshot().total), SETTLE_MS);
    const now = search.find(words);
    if (now.total) return end(now.total);
    stop = search.observe((s) => { if (s.query === words && s.total) end(s.total); });
  });
  if (!total) {
    search.clear();
    return false;
  }
  const wanted = Math.min(nth, total - 1);
  for (let i = 0; i < total && search.getSnapshot().activeIndex !== wanted; i += 1) search.next();
  return true;
}
