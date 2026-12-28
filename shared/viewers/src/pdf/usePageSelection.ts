import { useCallback, useEffect, useState, type RefObject } from "react";
import { align, cpSlice, normalizedRects, wordBoxes } from "./align";
import type { PageText, PendingSelection, Rect } from "./types";

export type Selected = PendingSelection & { runId?: number };

/** The passage being selected on the open page, matched to the page's stored text (what a citation quotes). */
export function usePageSelection({ page, runId, block, pageRef, scrollRef, resetOn }: {
  page: number;
  runId?: number;
  block?: PageText["blocks"][number];
  pageRef: RefObject<HTMLElement | null>;
  scrollRef: RefObject<HTMLElement | null>;
  /** The open source; another one drops the selection. */
  resetOn: string;
}) {
  const [pending, setPending] = useState<Selected | null>(null);
  const [selBox, setSelBox] = useState<Rect | null>(null);
  const [alignError, setAlignError] = useState<string | null>(null);

  const clearSelection = useCallback(() => {
    setPending(null);
    setSelBox(null);
    setAlignError(null);
  }, []);

  useEffect(() => clearSelection(), [page, runId, resetOn, clearSelection]);

  // Map DOM selections inside this page's text layer to stored-text offsets.
  useEffect(() => {
    let timer: number | undefined;
    // A click on the page itself (not on a button or the selection toolbar) that leaves nothing
    // selected deselects, as in any document. Clicks elsewhere keep the selection for the actions.
    let pressedOnPage = false;
    function onPress(e: PointerEvent) {
      const t = e.target as HTMLElement | null;
      pressedOnPage = !!t && !!scrollRef.current?.contains(t) && !t.closest("button, a, input, textarea, .pdf-sel-toolbar");
    }
    function check() {
      const sel = window.getSelection();
      const pageEl = pageRef.current;
      if (!pageEl) return;
      if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
        if (pressedOnPage) clearSelection();
        return;
      }
      const range = sel.getRangeAt(0);
      if (!pageEl.contains(range.startContainer) || !pageEl.contains(range.endContainer)) return;
      if (!block) {
        setPending(null);
        setAlignError("This page's stored text isn't available, so the selection can't be cited yet.");
        return;
      }
      const rects = normalizedRects(range, pageEl);
      const result = align(block.text, block.words ?? [], sel.toString(), rects);
      if (!result.ok) {
        setPending(null);
        setSelBox(null);
        setAlignError(result.reason);
        return;
      }
      setAlignError(null);
      setPending({
        runId,
        page,
        start: result.start,
        end: result.end,
        preview: cpSlice(block.text, result.start, result.end),
      });
      const boxes = wordBoxes(block.words ?? [], result.start, result.end);
      const last = boxes[boxes.length - 1];
      setSelBox(last ? [Math.min(...boxes.map((b) => b[0])), last[1], last[2], last[3]] : null);
    }
    function onChange() {
      window.clearTimeout(timer);
      timer = window.setTimeout(check, 200);
    }
    document.addEventListener("selectionchange", onChange);
    document.addEventListener("pointerdown", onPress, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("selectionchange", onChange);
      document.removeEventListener("pointerdown", onPress, true);
    };
  }, [block, page, runId, pageRef, scrollRef, clearSelection]);

  /** A passage picked from the list of stored text lines instead of on the page. */
  function choose(sel: PendingSelection) {
    setPending({ ...sel, runId });
    setAlignError(null);
    const boxes = wordBoxes(block?.words ?? [], sel.start, sel.end);
    setSelBox(boxes.length ? boxes[boxes.length - 1] : null);
  }

  return { pending, selBox, alignError, clearSelection, choose };
}
