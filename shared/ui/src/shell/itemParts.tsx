import { useRef, useState, type ReactNode } from "react";
import "./itemParts.css";

/**
 * The top of a details panel, the same on every screen: the item's label as a link with its format and size, the title,
 * its states as chips, then its buttons (the main one first; it is pale blue inside a panel).
 */
export function ItemHead({ label, tag, meta, title, status, actions, children }: {
  /** The item's label as a RefLink. */
  label?: ReactNode;
  /** A file's format, e.g. "PDF". */
  tag?: string;
  /** One quiet fact beside the label, e.g. "5 pages". */
  meta?: ReactNode;
  title: ReactNode;
  /** StatusChip elements. */
  status?: ReactNode;
  /** One or two buttons. */
  actions?: ReactNode;
  /** Lines about where the item came from. */
  children?: ReactNode;
}) {
  return (
    <header className="item-top">
      {(label || tag || meta) && (
        <div className="item-top-line">
          {label}
          {tag && <span className="file-tag">{tag}</span>}
          {meta && <span className="item-top-meta">{meta}</span>}
        </div>
      )}
      <h2>{title}</h2>
      {status && <div className="item-top-status">{status}</div>}
      {actions && <div className="item-top-actions">{actions}</div>}
      {children}
    </header>
  );
}

/**
 * One row of a PropertyList that is edited where it stands. It reads as plain text; a click, or Enter on it, puts the
 * editor in its place. `edit` draws the editor and calls `done` when it has saved or been given up; Escape gives up.
 */
export function EditProp({ label, name, value, empty, edit, readOnly, note }: {
  label: ReactNode;
  /** Plain name when `label` is not a string, e.g. "Author". */
  name?: string;
  /** What the row shows; nothing shows `empty`. */
  value?: ReactNode;
  /** The invitation when there is no value, e.g. "Add an author". */
  empty: string;
  edit: (done: () => void) => ReactNode;
  readOnly?: boolean;
  /** A quiet line under the value, e.g. "From the email". */
  note?: ReactNode;
}) {
  const [editing, setEditing] = useState(false);
  const row = useRef<HTMLElement>(null);
  const done = () => {
    setEditing(false);
    requestAnimationFrame(() => row.current?.querySelector<HTMLElement>(".edit-prop")?.focus());
  };
  const plain = name ?? (typeof label === "string" ? label : "value");
  const has = value !== undefined && value !== null && value !== "" && value !== false;
  return (
    <>
      <dt>{label}</dt>
      <dd ref={row}>
        {editing && !readOnly ? (
          <div onKeyDown={(e) => {
            if (e.key !== "Escape" || e.defaultPrevented) return;
            e.stopPropagation();
            done();
          }}>{edit(done)}</div>
        ) : readOnly ? (
          has ? value : <span className="muted">—</span>
        ) : (
          <button type="button" className={`edit-prop${has ? "" : " is-empty"}`} title={`Change ${plain.toLowerCase()}`}
            onClick={() => setEditing(true)}>
            <span className="sr-only">{`${plain}: `}</span>{has ? value : empty}
          </button>
        )}
        {note && <div className="edit-prop-note">{note}</div>}
      </dd>
    </>
  );
}
