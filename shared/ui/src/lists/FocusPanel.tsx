import { useEffect, useRef, type CSSProperties, type ReactNode, type RefObject } from "react";

const FOCUSABLE = "input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex='-1'])";

/** The inside of a popover that keyboard users can reach: focus moves to its first control when it opens, and
 * Escape closes it (an open select inside keeps Escape for itself). The popover's owner puts focus back on the
 * button that opened it. */
export function FocusPanel({ onClose, children, className, style, label, panelRef }: {
  onClose: () => void;
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
  label?: string;
  /** The panel element, for an owner that moves focus inside it. */
  panelRef?: RefObject<HTMLDivElement | null>;
}) {
  const own = useRef<HTMLDivElement>(null);
  const ref = panelRef ?? own;
  useEffect(() => {
    // After the popover's own open animation has placed it.
    const t = window.setTimeout(() => ref.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus(), 0);
    return () => window.clearTimeout(t);
    // Only on open: the panel element does not change while it is shown.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div ref={ref} className={className} style={style} role="group" aria-label={label}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        if ((e.target as HTMLElement).getAttribute("aria-expanded") === "true") return;
        e.stopPropagation();
        onClose();
      }}>
      {children}
    </div>
  );
}
