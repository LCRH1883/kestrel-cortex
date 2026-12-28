import type { KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { passageText } from "@caseorg/viewers/pdf/cite";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import type { Dimension, PendingTimelineGroup, TimelineGroup, TimelineItem } from "./api";
import { withMenu } from "../../claims/menuKit";
import { describesText, isRelationTag, itemTags } from "./adapter";
import type { TimelineMenu } from "./timelineMenus";
import { factSection, type PendingFactRow } from "./factRows";

interface Props {
  code: string;
  facts: PendingFactRow[];
  pendingGroups: PendingTimelineGroup[];
  from: string;
  to: string;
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

function FactRow({ fact, code, grouped }: { fact: PendingFactRow; code: string; grouped: boolean }) {
  const suggestion = (id: string) =>
    `/c/${encodeURIComponent(code)}/analysis/suggestions?status=all&sel=${encodeURIComponent(id)}`;
  return <tr>
    <td>{fact.date.written || "Undated"}</td>
    <td>
      <RefLink to={suggestion(fact.id)}>
        {fact.title || `${fact.label}: ${fact.action}`}
      </RefLink>
      {fact.title && <div className="cl-meta">{fact.label}: {fact.action}</div>}
      {fact.attribution && <div className="cl-meta">{fact.attribution}</div>}
    </td>
    <td>Pending review</td>
    <td>
      {fact.date.precision === "unplaced" && fact.date.written && <div>Not placed: date uncertain.</div>}
      {fact.date.precision === "month" && <div>Month only.</div>}
      {!grouped && fact.possible_conflicts?.map(id => <div key={id}>
        Possible conflict with <RefLink to={suggestion(id)}>{id}</RefLink>
      </div>)}
      {fact.possible_duplicates.length > 0 && <div>
        Check existing event:{" "}
        {fact.possible_duplicates.map((event, index) => <span key={event.id}>
          {index > 0 && "; "}<RefLink to={chronologyEventUrl(code, event.id)}>{event.label}</RefLink>
        </span>)}
      </div>}
    </td>
    <td>{code}</td>
  </tr>;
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
  const grouped = new Set(p.pendingGroups.flatMap(group => group.accounts.map(account => account.id)));
  const groupLabel = (id: string) => p.groups.find((g) => g.id === id)?.label ?? id;
  const sections: { title: string; rows: TimelineItem[] }[] = [
    { title: "On the timeline", rows: p.placed },
    { title: "Earlier, outside the window", rows: p.earlier },
    { title: "Later, outside the window", rows: p.later },
    { title: "Undated", rows: p.undated },
  ];
  return (
    <div className="mp-table tl-table">
      {sections.map(({ title, rows }) => (
        <table key={title} aria-label={title}>
          <caption>
            {title} · {rows.length}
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
            {rows.length === 0 && (
              <tr className="tl-table-none">
                <td colSpan={5}>None.</td>
              </tr>
            )}
            {rows.map((it) => (
              <tr
                key={it.id}
                aria-selected={p.selected === it.id}
                className={[p.selected === it.id ? "mp-sel" : "", p.linked.has(it.id) ? "tl-tr-linked" : ""].join(" ").trim() || undefined}
                {...(p.menu ? withMenu(rowKeys(it.id, p.onSelect), p.menu.bind(it.id)) : rowKeys(it.id, p.onSelect))}
              >
                <td className="num">
                  {dateText(it.date_label) || "Undated"}
                  {it.date_text && it.date_text !== it.date_label && <div className="cl-meta">source says “{it.date_text}”</div>}
                  {p.dimension === "reported" && <div className="cl-meta">Statement made {it.recorded_on ? formatDate(it.recorded_on) : "on an unknown date"}</div>}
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
      {p.pendingGroups.length > 0 && (
        <section aria-label="Possible connections between pending accounts">
          <h3>Possible connections between pending accounts</h3>
          {p.pendingGroups.map(group => (
            <details key={group.id}>
              <summary>
                {group.has_conflict && group.has_corroboration ? "Possible corroboration and conflict"
                  : group.has_conflict ? "Possible conflict" : group.has_corroboration ? "Possible corroboration" : "Possibly related"}
                {" · "}{group.source_count} distinct source groups
              </summary>
              <ul>
                {group.accounts.map(account => (
                  <li key={account.id}>
                    <RefLink to={account.source.href}>{account.source.label}</RefLink>
                    {" · "}<q>{passageText(account.source)}</q>{account.source.words_truncated ?? account.source.quote_truncated ? "… · " : " · "}
                    {account.relations.includes("conflict") && "Possible conflict · "}
                    {account.relations.includes("corroboration") && "Possible corroboration · "}
                    <RefLink to={`/c/${encodeURIComponent(p.code)}/analysis/suggestions?status=all&sel=${encodeURIComponent(account.id)}`}>
                      Review proposal
                    </RefLink>
                  </li>
                ))}
              </ul>
            </details>
          ))}
        </section>
      )}
      {p.facts.length > 0 && (
        <table aria-label="Pending timeline proposals">
          <caption>Pending timeline proposals · {p.facts.length}</caption>
          <thead>
            <tr>
              <th scope="col">Source date</th>
              <th scope="col">Proposal</th>
              <th scope="col">Lane</th>
              <th scope="col">Date notes</th>
              <th scope="col">Case</th>
            </tr>
          </thead>
          <tbody>
            {[...p.facts].sort((a, b) => factSection(a, p.from, p.to) - factSection(b, p.from, p.to)).map((fact) =>
              <FactRow key={fact.id} code={p.code} fact={fact} grouped={grouped.has(fact.id)} />
            )}
          </tbody>
        </table>
      )}
    </div>
  );
}
