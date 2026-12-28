import { ArrowDownOutlined, ArrowUpOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Fragment, type KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { claimUrl } from "@caseorg/ui/links/urls";
import { incidentUrl } from "../insights/links";
import type { KeyEventMetrics, KeyEventRow, KeyEventSort } from "../insights/types";
import { SORTS } from "./api";
import type { Column, ColumnKey } from "./columns";
import { betweennessText, bridgesText, disputeText, sourcesText } from "./format";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { withMenu } from "../../claims/menuKit";
import { useKeyEventMenu } from "./keyEventMenus";
import { PriorityMark } from "./ui";

interface Props {
  code: string;
  rows: KeyEventRow[];
  /** Columns beside the event itself. */
  columns: Column[];
  /** The columns are the usual ones, so they may step aside when the list is narrow. */
  usual: boolean;
  sort: KeyEventSort;
  selected?: number;
  onSelect: (id: number) => void;
  onSort: (s: KeyEventSort) => void;
}

/** One row per event, one column per raw indicator, the user's priority in its own column. Keyboard: Tab to a row,
 * Enter or Space selects, arrow keys move between rows. */
export function KeyEventsTable({ code, rows, columns, usual, sort, selected, onSelect, onSort }: Props) {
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
  const sortLabel = SORTS.find((x) => x.value === sort)?.label ?? sort;
  return (
    <div className={`ke-table${usual ? " ke-usual" : ""}`}>
      <table aria-label="Events and their indicators">
        <caption>
          {rows.length} {rows.length === 1 ? "event" : "events"}, sorted by {sortLabel.toLowerCase()} only. Each column is
          a separate indicator; none is combined into a score.
        </caption>
        <thead>
          <tr>
            <Head label="Event" sort="date" on={sort === "date"} onSort={onSort} />
            {columns.map(({ key, ...c }) => <Head key={key} {...c} col={key} on={!!c.sort && c.sort === sort} onSort={onSort} />)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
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
                  <div className="ke-ev-title" title={r.event.description}>{r.event.description}</div>
                  <div className="ke-sub ke-ev-meta">
                    <span>{r.event.date_label ? dateText(r.event.date_label) : "Date unknown"}</span>
                    {r.incidents.length > 0 && <Refs ids={r.incidents.map((i) => i.local_id)} href={(id) => incidentUrl(code, id)} />}
                    {r.metrics.dispute.disputed && <span className="ke-disputed"><WarningOutlined aria-hidden /> Disputed</span>}
                  </div>
                </td>
                {columns.map((c) => (
                  <td key={c.key} data-col={c.key} className={c.num ? "num" : undefined}><Cell code={code} column={c.key} row={r} /></td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
      {menu}
    </div>
  );
}

function Head({ label, hint, sort, num, col, on, onSort }: Omit<Column, "key"> & { col?: string; on: boolean; onSort: Props["onSort"] }) {
  const first = sort === "date" ? "ascending" : "descending";
  return (
    <th scope="col" data-col={col} className={num ? "num" : undefined} aria-sort={on ? first : undefined} title={hint}
      onFocus={(e) => e.currentTarget.scrollIntoView({ block: "nearest", inline: "nearest" })}>
      {sort ? (
        <button type="button" className={`ke-sortbtn${on ? " is-on" : ""}`} title={`Sort by ${label.toLowerCase()} only`} onClick={() => onSort(sort)}>
          <span>{label}</span>
          {on && (first === "ascending" ? <ArrowUpOutlined aria-hidden /> : <ArrowDownOutlined aria-hidden />)}
        </button>
      ) : label}
    </th>
  );
}

function Cell({ code, column, row }: { code: string; column: ColumnKey; row: KeyEventRow }) {
  const m = row.metrics;
  switch (column) {
    case "priority":
      return <PriorityMark priority={row.review?.priority} short />;
    case "coverage":
      return <IssueCoverage code={code} m={m} />;
    case "degree":
      return <>{m.degree}</>;
    case "sources": {
      const src = sourcesText(m.sources);
      return <span title={[src.main, src.sub].filter(Boolean).join(" · ")}>{m.sources.origins}</span>;
    }
    case "dispute":
      return <>{disputeText(m).split(" · ").map((t) => <div key={t}>{t}</div>)}</>;
    case "gaps":
      return <>{m.gaps.length}</>;
    case "betweenness":
      return <>{betweennessText(m.betweenness)}</>;
    case "articulation":
      return m.articulation ? <span className="ke-yes">Yes</span> : <>No</>;
    case "bridges":
      return <>{bridgesText(m) || <span className="ke-sub">—</span>}</>;
    case "cases":
      return <span className="mono">{m.cross_case.cases.join(" ")}</span>;
  }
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
          through incidents: <Refs ids={c.indirect_claims} href={claim} />
        </div>
      )}
    </>
  );
}
