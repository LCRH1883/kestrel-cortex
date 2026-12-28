import { type ReactNode, type RefObject, useLayoutEffect, useRef } from "react";
import { clampToolbarLeft } from "./selToolbar";

/**
 * The floating toolbar under a PDF selection. It starts below the selection and moves left (or wraps) so it never
 * runs past the viewer's visible edge, which would add a horizontal scrollbar.
 */
export function SelectionToolbar({ box, scrollRef, children }: {
  /** The selection's normalised rectangle on the page: [x0, y0, x1, y1]. */
  box: readonly [number, number, number, number];
  scrollRef: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const bar = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = bar.current;
    const page = el?.offsetParent as HTMLElement | null;
    const scroll = scrollRef.current;
    if (!el || !page || !scroll) return;
    const place = () => {
      const pageRect = page.getBoundingClientRect();
      const scrollRect = scroll.getBoundingClientRect();
      const viewLeft = scrollRect.left + scroll.clientLeft;
      const visibleLeft = Math.max(0, viewLeft - pageRect.left);
      const visibleRight = Math.min(page.clientWidth, viewLeft + scroll.clientWidth - pageRect.left);
      el.style.maxWidth = `${Math.max(0, visibleRight - visibleLeft)}px`;
      // Measure at the visible left edge, where it has the most room; at the selection it would already shrink.
      el.style.left = `${visibleLeft}px`;
      const left = clampToolbarLeft(box[0] * page.clientWidth, el.offsetWidth, visibleLeft, visibleRight);
      el.style.left = `${left}px`;
    };
    place();
    window.addEventListener("resize", place);
    scroll.addEventListener("scroll", place);
    return () => {
      window.removeEventListener("resize", place);
      scroll.removeEventListener("scroll", place);
    };
  }, [box, scrollRef]);
  return (
    <div
      ref={bar}
      className="pdf-sel-toolbar"
      style={{ left: `${box[0] * 100}%`, top: `${box[3] * 100}%` }}
      onMouseDown={(e) => e.preventDefault()}
    >
      {children}
    </div>
  );
}
