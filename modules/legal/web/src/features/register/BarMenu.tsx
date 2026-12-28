import { DownOutlined } from "@caseorg/ui/icons";
import { Popover } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * A menu button in a list's filter bar that opens a small form (a searchable party or claim picker, a date), for
 * filters with too many choices for a list of ticks. Escape closes it and goes back to the button.
 */
export function BarMenu({ label, name, on, children }: {
  label: string;
  /** Accessible name when the visible words are not enough. */
  name?: string;
  /** What is chosen, shown after the label; nothing while the filter is off. */
  on?: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => panel.current?.querySelector<HTMLElement>("input")?.focus({ preventScroll: true }), 60);
    return () => window.clearTimeout(timer);
  }, [open]);
  return (
    <Popover trigger="click" placement="bottomRight" arrow={false} open={open} onOpenChange={setOpen} content={
      <div ref={panel} className="bar-menu" role="group" aria-label={name ?? label} onKeyDown={(e) => {
        if (e.key !== "Escape" || e.defaultPrevented) return;
        e.stopPropagation();
        setOpen(false);
        button.current?.focus();
      }}>
        {children}
      </div>
    }>
      <button ref={button} type="button" className="pick" aria-label={on ? `${name ?? label}: ${on}` : name}
        aria-haspopup="dialog" aria-expanded={open}>
        {on ? <><span className="pick-label">{label}:</span><span className="pick-value">{on}</span></> : <span className="pick-value">{label}</span>}
        <DownOutlined className="pick-mark" />
      </button>
    </Popover>
  );
}
