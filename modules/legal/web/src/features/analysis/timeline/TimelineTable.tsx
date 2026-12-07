import type { KeyboardEvent } from "react";
import type { Dimension, TimelineGroup, TimelineItem } from "./api";
import { withMenu } from "../../claims/menuKit";
import { describesText, isRelationTag, itemTags } from "./adapter";
import type { TimelineMenu } from "./timelineMenus";

interface Props {
  placed: TimelineItem[];
  earlier: TimelineItem[];
  later: TimelineItem[];
  undated: TimelineItem[];
  groups: TimelineGroup[];
  dimension: Dimension;
  selected?: string;
  linked: Set<string>;
  onSelect: (id: string) => void;
  menu?: TimelineMenu;
}

function rowKeys(id: string, onSelect: (id: string) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(id),
    onKeyDown: (e: KeyboardEvent) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(id);
      }
    },
  };
}

/** Every item on the timeline and in its context lists, as keyboard-reachable tables. */
export function TimelineTable(p: Props) {
  const groupLabel = (id: string) => p.groups.find((g) => g.id === id)?.label ?? id;
  const sections: { title: string; rows: TimelineItem[] }[] = [
    { title: "On the timeline", rows: p.placed },
    { title: "Earlier, outside the window", rows: p.earlier },
    { title: "Later, outside the window", rows: p.later },
    { title: "Undated", rows: p.undated },
  ];
  return (
    <div className="mp-table tl-table">
      {sections.map((s) => (
        <table key={s.title} aria-label={s.title}>
          <caption>
            {s.title} · {s.rows.length}
          </caption>
          <thead>
            <tr>
              <th scope="col">{p.dimension === "statement" ? "Statement date" : "Date"}</th>
              <th scope="col">Item</th>
              <th scope="col">Lane</th>
              <th scope="col">Date notes</th>
              <th scope="col">Cases</th>
            </tr>
          </thead>
          <tbody>
            {s.rows.length === 0 && (
              <tr className="tl-table-none">
                <td colSpan={5}>None.</td>
              </tr>
            )}
            {s.rows.map((it) => (
              <tr
                key={it.id}
                aria-selected={p.selected === it.id}
                className={[p.selected === it.id ? "mp-sel" : "", p.linked.has(it.id) ? "tl-tr-linked" : ""].join(" ").trim() || undefined}
                {...(p.menu ? withMenu(rowKeys(it.id, p.onSelect), p.menu.bind(it.id)) : rowKeys(it.id, p.onSelect))}
              >
                <td className="num">
                  {it.date_label || "Undated"}
                  {it.date_text && it.date_text !== it.date_label && <div className="cl-meta">source says “{it.date_text}”</div>}
                  {it.time && it.timezone && <div className="cl-meta">{it.timezone}</div>}
                </td>
                <td>
                  <div className="mp-cell-title">{it.label}</div>
                  <div className="cl-meta">
                    {it.type === "account" ? it.relation_label || "Account" : it.role_label || "Event"}
                    {describesText(it) ? ` · ${describesText(it)}` : ""}
                    {p.linked.has(it.id) ? " · linked to the selection" : ""}
                  </div>
                </td>
                <td>{groupLabel(it.group)}</td>
                <td>{itemTags(it, p.dimension).filter((t, i) => !isRelationTag(it, t, i)).join(" · ") || "—"}</td>
                <td className="mono">{it.cases.join(" ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </div>
  );
}
