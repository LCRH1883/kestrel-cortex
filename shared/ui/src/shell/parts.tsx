import { AiIcon, DownOutlined, RightOutlined } from "../icons";
import { useId, useState, type ButtonHTMLAttributes, type CSSProperties, type ReactNode } from "react";

/**
 * Building blocks that replace cards: sections with a
 * collapsible header and a divider, label/value property rows, and
 * selectable list rows with an accent bar.
 */

export function PanelSection({
  title,
  count,
  extra,
  defaultOpen = true,
  children,
}: {
  title: ReactNode;
  count?: number;
  extra?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const bodyId = useId();
  return (
    <section className="ps">
      <div className="ps-head">
        <button
          type="button"
          className="ps-toggle"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen(!open)}
        >
          {open ? <DownOutlined aria-hidden /> : <RightOutlined aria-hidden />}
          <span className="ps-title">{title}</span>
          {count !== undefined && <span className="ps-count num">{count}</span>}
        </button>
        {extra && <span className="ps-extra">{extra}</span>}
      </div>
      <div id={bodyId} className="ps-body" hidden={!open}>
        {children}
      </div>
    </section>
  );
}

/** Label/value pairs stack in narrow inspectors. Use <Prop> rows inside. */
export function PropertyList({ children, labelWidth = 104 }: { children: ReactNode; labelWidth?: number }) {
  return (
    <dl className="props" style={{ "--prop-label-width": `${labelWidth}px` } as CSSProperties}>
      {children}
    </dl>
  );
}

export function Prop({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children ?? <span className="muted">—</span>}</dd>
    </>
  );
}

/** A selectable 28px list row (or taller when it has a second line). */
/** Every list row's focusable element, for arrow-key helpers (plain rows and rows with links). */
export const LIST_ROW_SELECTOR = "button.lr, .lr-hit";

export function ListRow({
  selected,
  title,
  meta,
  trailing,
  secondary,
  className,
  withLinks,
  ...rest
}: {
  selected?: boolean;
  title: ReactNode;
  /** Grey text on the same line, before the trailing slot. */
  meta?: ReactNode;
  trailing?: ReactNode;
  /** Optional second line (two-line rows, e.g. email or search results). */
  secondary?: ReactNode;
  /**
   * Set when meta, trailing or secondary hold links to other items (RefLink). The row is then a
   * plain container: the title is the button, stretched over the row, and the links sit above it.
   */
  withLinks?: boolean;
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, "title">) {
  const cls = `lr${secondary ? " lr-2" : ""}${className ? ` ${className}` : ""}`;
  if (withLinks) {
    return (
      <div className={`${cls} lr--links`} aria-current={selected ? "true" : undefined}>
        <span className="lr-line">
          <button type="button" className="lr-hit lr-title" aria-current={selected ? "true" : undefined} {...rest}>
            {title}
          </button>
          {meta && <span className="lr-meta">{meta}</span>}
          {trailing && <span className="lr-trailing">{trailing}</span>}
        </span>
        {secondary && <span className="lr-secondary">{secondary}</span>}
      </div>
    );
  }
  return (
    <button type="button" className={cls} aria-current={selected ? "true" : undefined} {...rest}>
      <span className="lr-line">
        <span className="lr-title">{title}</span>
        {meta && <span className="lr-meta">{meta}</span>}
        {trailing && <span className="lr-trailing">{trailing}</span>}
      </span>
      {secondary && <span className="lr-secondary">{secondary}</span>}
    </button>
  );
}

/** A row of tools under the page header (48px). The page's title and main buttons belong in PageHeader. */
export function Toolbar({ children }: { children: ReactNode }) {
  return <div className="tb">{children}</div>;
}

/**
 * An AI suggestion waiting for a decision: teal, marked ✦, with Accept (type="primary"), Edit and Dismiss as `actions`.
 * Nothing is applied until someone accepts it.
 */
export function AiBox({ title, note, actions, children }: {
  /** Where it came from, e.g. "Suggested from the file's properties". */
  title: ReactNode;
  /** A quiet line under the suggestion, e.g. its source passage or a reason. */
  note?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="ai-box" role="group" aria-label="AI suggestion">
      <div className="ai-box-head"><AiIcon />{title}</div>
      {children}
      {note && <div className="ai-box-note">{note}</div>}
      {actions && <div className="ai-box-actions">{actions}</div>}
    </div>
  );
}

/** Nothing here yet: what the screen is for in one sentence, and one button to start. */
export function EmptyState({ icon, title, children, actions }: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="empty-state">
      {icon && <span className="empty-state-icon" aria-hidden>{icon}</span>}
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {actions && <div className="empty-state-actions">{actions}</div>}
    </div>
  );
}

/** A state as a mark and a word, never a colour alone. */
export function StatusChip({ tone = "neutral", children, title }: {
  tone?: "ok" | "warn" | "bad" | "info" | "neutral";
  children: ReactNode;
  title?: string;
}) {
  return <span className={`status-chip${tone === "neutral" ? "" : ` status-chip--${tone}`}`} title={title}>{children}</span>;
}
