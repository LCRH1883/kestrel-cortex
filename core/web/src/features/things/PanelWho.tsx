import type { ReactNode } from "react";
import "./itemTable.css";

/** The top of a person's, party's or thing's details: their mark, name, one quiet line, then their role and state. */
export function PanelWho({ mark, name, sub, chips, children }: {
  mark?: ReactNode;
  name: ReactNode;
  sub?: ReactNode;
  chips?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="who">
      <div className="who-line">
        {mark}
        <div>
          <h2>{name}</h2>
          {sub && <p>{sub}</p>}
        </div>
      </div>
      {chips && <div className="who-chips">{chips}</div>}
      {children}
    </header>
  );
}

/** Dated or labelled lines in a details panel: a date (or a label), the item as a link, and a quiet line under it. */
export function PanelLines({ label, rows }: {
  label: string;
  rows: { key: string | number; lead: ReactNode; main: ReactNode; under?: ReactNode }[];
}) {
  return (
    <ul className="panel-lines" aria-label={label}>
      {rows.map((r) => (
        <li key={r.key}>
          <span className="panel-lines-lead num">{r.lead}</span>
          <span>{r.main}{r.under && <span className="panel-lines-under">{r.under}</span>}</span>
        </li>
      ))}
    </ul>
  );
}
