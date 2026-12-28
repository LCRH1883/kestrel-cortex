import type { KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, taskUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { withMenu } from "../../claims/menuKit";
import type { GapRow } from "../insights/types";
import { appPath } from "../keyEvents/ui";
import { useGapMenu, type GapTab } from "./gapMenus";
import { GapTypeChip } from "./GapTypeChip";
import { shortGap } from "./gapWords";
import { TargetText } from "./TargetText";

function rowKeys(r: GapRow, onSelect: (r: GapRow) => void) {
  return {
    tabIndex: 0,
    onClick: () => onSelect(r),
    onKeyDown: (e: KeyboardEvent<HTMLTableRowElement>) => {
      if (e.target !== e.currentTarget) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        onSelect(r);
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const sib = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling;
        (sib as HTMLElement | null)?.focus();
      }
    },
  };
}

/** The gap's task in words, as a link while it is open. */
function TaskCell({ code, r }: { code: string; r: GapRow }) {
  if (!r.task) return <>None</>;
  if (r.task.status !== "not_pursued") {
    return (
      <RefLink to={taskUrl(code, r.task.id)} title={r.task.title ? `Open task: ${r.task.title}` : "Open the task"}>
        {r.task.status_label}
      </RefLink>
    );
  }
  return (
    <>
      Not pursued
      {r.task.rationale && <div className="cl-meta gp-rationale" title={r.task.rationale}>{r.task.rationale}</div>}
    </>
  );
}

/**
 * The gap's target with its reference as a link. Only the ID ("P2", "A12") is the link when there is one, so a click
 * on the rest of the cell still selects the row; a target without an ID links its whole label.
 */
function TargetRef({ t }: { t: GapRow["target"] }) {
  const href = t.href ? appPath(t.href) : null;
  const lead = t.local_id ?? /^([A-Z]{1,3}-?\d+)(?=[:\s])/.exec(t.label)?.[1];
  if (!href) return <TargetText t={t} />;
  if (!lead) {
    return (
      <RefLink to={href} title={`Open ${t.label}`}>
        {t.label}
      </RefLink>
    );
  }
  const rest = t.label.startsWith(lead) ? t.label.slice(lead.length) : ` ${t.label}`;
  return (
    <>
      <RefLink to={href} title={`Open ${t.label}`}>
        <span className="id">{lead}</span>
      </RefLink>
      {rest}
    </>
  );
}

/** The gaps as a table that works from the keyboard: Enter or Space selects, the arrow keys move between rows. */
export function GapTable({
  code,
  rows,
  selected,
  onSelect,
  onShow,
}: {
  code: string;
  rows: GapRow[];
  selected: string | null;
  onSelect: (r: GapRow) => void;
  onShow: (r: GapRow, tab: GapTab) => void;
}) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useGapMenu(code, onShow);
  return (
    <div className="mp-table gp-table">
      <table aria-label="Analysis gaps">
        <caption className="sr-only">
          Gaps · {rows.length}. Select a row (Enter) to turn it into a task, defer it or record it as not pursued.
        </caption>
        <thead>
          <tr>
            <th scope="col">What is missing</th>
            <th scope="col" className="gp-col-claim">Claim</th>
            <th scope="col" className="gp-col-type">Gap type</th>
            <th scope="col" className="gp-col-task">Task</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.key}
              aria-selected={selected === r.key}
              className={selected === r.key ? "mp-sel" : undefined}
              data-key={r.key}
              {...withMenu(rowKeys(r, onSelect), bind(() => rowMenu(r)))}
            >
              <td>
                <div className="gp-what mp-cell-title" title={r.message}>{shortGap(r.message)}</div>
                <div className="gp-about" title={r.target.label}>About <TargetRef t={r.target} /></div>
              </td>
              <td>
                {r.claim ? (
                  <RefLink to={claimUrl(code, r.claim)} title={`Open allegation ${r.claim}`}>
                    <span className="id">{r.claim}</span>
                  </RefLink>
                ) : (
                  "—"
                )}
              </td>
              <td><GapTypeChip type={r.type} label={r.type_label} /></td>
              <td className="gp-task"><TaskCell code={code} r={r} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      {menu}
    </div>
  );
}
