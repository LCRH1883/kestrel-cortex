import { CalendarOutlined, CloseOutlined, DisplayIcon, DownOutlined } from "@caseorg/ui/icons";
import { Button, Input, Popover } from "antd";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import "./viewBar.css";

/**
 * The right-hand end of a chronology screen's filter bar: "Display" (how the page is drawn: order, columns, compared
 * cases) and the date window. Shared by the list, the timeline, compare, storyline, the map and key events.
 */
function BarPopover({ label, name, icon, children, on, className, align = "bottomRight" }: {
  label: ReactNode;
  /** Accessible name when the visible words are not enough. */
  name?: string;
  icon?: ReactNode;
  children: ReactNode;
  /** Something in it differs from the usual: a dot and words for screen readers. */
  on?: boolean;
  className?: string;
  align?: "bottomRight" | "bottomLeft";
}) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => {
      panel.current?.querySelector<HTMLElement>("input:not([disabled]), button, select, a[href], [tabindex='0']")?.focus({ preventScroll: true });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [open]);
  return (
    <Popover trigger="click" placement={align} arrow={false} open={open} onOpenChange={setOpen} content={
      <div ref={panel} className={`vb-panel${className ? ` ${className}` : ""}`} role="group" aria-label={name ?? (typeof label === "string" ? label : undefined)}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || e.defaultPrevented) return;
          e.stopPropagation();
          setOpen(false);
          button.current?.focus();
        }}>
        {children}
      </div>
    }>
      <button ref={button} type="button" className="pick" aria-label={name} aria-haspopup="dialog" aria-expanded={open}>
        {icon}
        <span className="pick-value">{label}</span>
        {on && <span className="vb-on"><span className="sr-only"> (changed)</span></span>}
      </button>
    </Popover>
  );
}

export function DisplayMenu({ children, on }: { children: ReactNode; on?: boolean }) {
  return <BarPopover label="Display" icon={<DisplayIcon />} on={on}>{children}</BarPopover>;
}

/** One group in a Display menu: a small heading and its controls. */
export function DisplayGroup({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="vb-group" aria-label={title}>
      <h3>{title}</h3>
      {children}
      {note && <p className="vb-note">{note}</p>}
    </section>
  );
}

/** A filter with its own form, shown as a pill: "Show: Master chronology ⌄". */
export function PillPopover({ label, value, children }: { label: string; value: string; children: ReactNode }) {
  return (
    <span className="vb-pill">
      <BarPopover align="bottomLeft" name={`${label}: ${value}`} label={
        <><span className="pick-label">{label}:</span> {value} <DownOutlined className="pick-mark" /></>
      }>{children}</BarPopover>
    </span>
  );
}

/** "1 Mar 2024 – 31 Jul 2024", "From 1 Mar 2024", "Until …" or "All dates". */
export function windowText(from?: string, to?: string): string {
  if (from && to) return `${formatDate(from)} – ${formatDate(to)}`;
  if (from) return `From ${formatDate(from)}`;
  if (to) return `Until ${formatDate(to)}`;
  return "All dates";
}

/** The date window of a page (?from=&to=), as a button showing it. */
export function DateWindow({ from, to, onChange, note }: {
  from?: string;
  to?: string;
  onChange: (next: { from?: string; to?: string }) => void;
  note?: ReactNode;
}) {
  const set = !!(from || to);
  return (
    <span className="vb-window">
      <BarPopover label={windowText(from, to)} name={`Dates: ${windowText(from, to)}`} icon={<CalendarOutlined />}>
        <DisplayGroup title="Show dates" note={note}>
          <div className="vb-dates">
            <label><span>From</span>
              <Input type="date" aria-label="Window from" value={from ?? ""} max={to}
                onChange={(e) => onChange({ from: e.target.value || undefined, to })} />
            </label>
            <label><span>To</span>
              <Input type="date" aria-label="Window to" value={to ?? ""} min={from}
                onChange={(e) => onChange({ from, to: e.target.value || undefined })} />
            </label>
          </div>
          {set && <Button size="small" onClick={() => onChange({})}>Show all dates</Button>}
        </DisplayGroup>
      </BarPopover>
      {set && (
        <button type="button" className="vb-clear" aria-label="Clear the date filter" title="Show all dates" onClick={() => onChange({})}>
          <CloseOutlined />
        </button>
      )}
    </span>
  );
}
