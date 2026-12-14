import { ArrowDownOutlined, ArrowUpOutlined } from "@ant-design/icons";
import { Fragment, type KeyboardEvent, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { incidentUrl } from "../insights/links";
import type { KeyEventMetrics, KeyEventRow, KeyEventSort } from "../insights/types";
import { betweennessText, bridgesText, disputeText, sourcesText } from "./format";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { withMenu } from "../../claims/menuKit";
import { useKeyEventMenu } from "./keyEventMenus";
import { PriorityMark } from "./ui";

interface Props {
  code: string;
  rows: KeyEventRow[];
  sort: KeyEventSort;
  selected?: number;
  onSelect: (id: number) => void;
  onSort: (s: KeyEventSort) => void;
}

interface Col {
  key: string;
  label: string;
  /** Second header line in plain words. */
  hint?: string;
  sort?: KeyEventSort;
  num?: boolean;
}

const COLS: Col[] = [
  { key: "event", label: "Event", hint: "date · description", sort: "date" },
  { key: "priority", label: "Your priority", hint: "your review", sort: "priority" },
  { key: "coverage", label: "Issue coverage", hint: "allegations · elements", sort: "issue_coverage" },
  { key: "degree", label: "Connected events", hint: "degree", sort: "degree", num: true },
  { key: "betweenness", label: "Betweenness", hint: "0 to 1", sort: "betweenness", num: true },
  { key: "articulation", label: "Joins parts", hint: "articulation point", sort: "articulation" },
  { key: "bridges", label: "Incidents joined", hint: "two or more" },
  { key: "sources", label: "Sources", hint: "copies · origins", sort: "independent_sources" },
  { key: "dispute", label: "Dispute", sort: "dispute" },
  { key: "cases", label: "Cases", sort: "cross_case" },
  { key: "gaps", label: "Gaps", sort: "gaps", num: true },
];

/** One row per event, one column per raw indicator, the user's priority in its own column. Keyboard: Tab to a row,
 * Enter or Space selects, arrow keys move between rows. */
export function KeyEventsTable({ code, rows, sort, selected, onSelect, onSort }: Props) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useKeyEventMenu(code, onSelect);
  const keyDown = (e: KeyboardEvent<HTMLTableRowElement>, id: number) => {
    if (e.target !== e.currentTarget) return; // a link inside the row handles its own keys
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect(id);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const row = e.currentTarget;
      const next = (e.key === "ArrowDown" ? row.nextElementSibling : row.previousElementSibling) as HTMLElement | null;
      // Scroll only vertically: focusing a wide row would otherwise slide the columns under the fixed event column.
      next?.focus({ preventScroll: true });
      (next?.firstElementChild as HTMLElement | null)?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  };
  const sortLabel = COLS.find((c) => c.sort === sort)?.label ?? sort;
  return (
    <div className="ke-table">
      <table aria-label="Events and their indicators">
        <caption>
          {rows.length} {rows.length === 1 ? "event" : "events"}, sorted by {sortLabel.toLowerCase()} only. Each column is
          a separate indicator; none is combined into a score.
        </caption>
        <thead>
          <tr>
            {COLS.map((c) => {
              const on = c.sort === sort;
              const dir = c.sort === "date" ? "ascending" : "descending";
              const head: ReactNode = (
                <>
                  <span>{c.label}</span>
                  {on && (dir === "ascending" ? <ArrowUpOutlined aria-hidden /> : <ArrowDownOutlined aria-hidden />)}
                </>
              );
              return (
                <th key={c.key} scope="col" className={c.num ? "num" : undefined} aria-sort={on ? dir : undefined}>
                  {c.sort ? (
                    <button
                      type="button"
                      className={`ke-sortbtn${on ? " is-on" : ""}`}
                      title={`Sort by ${c.label.toLowerCase()} only`}
                      onClick={() => onSort(c.sort!)}
                    >
                      {head}
                    </button>
                  ) : (
                    head
                  )}
                  {c.hint && <div className="ke-sub">{c.hint}</div>}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const m = r.metrics;
            const src = sourcesText(m.sources);
            const sel = selected === r.event.id;
            return (
              <tr
                key={r.event.id}
                data-event={r.event.id}
                tabIndex={0}
                aria-selected={sel}
                className={sel ? "ke-sel" : undefined}
                {...withMenu(
                  {
                    onClick: () => onSelect(r.event.id),
                    onKeyDown: (e: KeyboardEvent<HTMLTableRowElement>) => keyDown(e, r.event.id),
                  },
                  bind(() => rowMenu(r)),
                )}
              >
                <td className="ke-ev">
                  <div className="ke-sub">{r.event.date_label || "Date unknown"}</div>
                  <div className="ke-ev-title">{r.event.description}</div>
                  {r.incidents.length > 0 && (
                    <div className="ke-sub">
                      <Refs ids={r.incidents.map((i) => i.local_id)} href={(id) => incidentUrl(code, id)} />
                    </div>
                  )}
                </td>
                <td>
                  <PriorityMark priority={r.review?.priority} short />
                </td>
                <td>
                  <IssueCoverage code={code} m={m} />
                </td>
                <td className="num">{m.degree}</td>
                <td className="num">{betweennessText(m.betweenness)}</td>
                <td className="nowrap">{m.articulation ? <span className="ke-yes">Yes</span> : "No"}</td>
                <td>{bridgesText(m) || <span className="ke-sub">—</span>}</td>
                <td className="nowrap">
                  <div>{src.main}</div>
                  {src.sub && <div className="ke-sub">{src.sub}</div>}
                </td>
                <td className="nowrap">
                  {disputeText(m)
                    .split(" · ")
                    .map((t) => (
                      <div key={t}>{t}</div>
                    ))}
                </td>
                <td className="mono">{m.cross_case.cases.join(" ")}</td>
                <td className="num">{m.gaps.length}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {menu}
    </div>
  );
}

/** Local ids as links, separated by commas. */
function Refs({ ids, href }: { ids: string[]; href: (id: string) => string }) {
  return (
    <>
      {ids.map((id, i) => (
        <Fragment key={id}>
          {i > 0 && ", "}
          <RefLink to={href(id)}>
            <span className="id">{id}</span>
          </RefLink>
        </Fragment>
      ))}
    </>
  );
}

/** Issue coverage: allegation codes (links) · element count, and allegations reached only through incidents. */
export function IssueCoverage({ code, m }: { code: string; m: KeyEventMetrics }) {
  const c = m.issue_coverage;
  const n = c.direct_elements.length;
  const claim = (id: string) => claimUrl(code, id);
  return (
    <>
      <div>
        {c.direct_claims.length > 0 && <Refs ids={c.direct_claims} href={claim} />}
        {c.direct_claims.length > 0 && n > 0 && " · "}
        {n > 0 && `${n} ${n === 1 ? "element" : "elements"}`}
        {c.direct_claims.length === 0 && n === 0 && !c.claim_level?.length && "None recorded"}
      </div>
      {!!c.claim_level?.length && (
        <div className="ke-sub ke-claim-level">
          allegation-level, no element: <Refs ids={c.claim_level.map((x) => x.claim)} href={claim} />
        </div>
      )}
      {c.indirect_claims.length > 0 && (
        <div className="ke-sub">
          via incidents: <Refs ids={c.indirect_claims} href={claim} />
        </div>
      )}
    </>
  );
}
