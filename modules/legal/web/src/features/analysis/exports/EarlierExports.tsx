import { Alert, Input, Skeleton } from "antd";
import type { KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { LIST_ROW_SELECTOR, ListRow } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { errorText, exportUrl, STATUS_MARK } from "./api";
import { useExportMenu } from "./exportMenus";
import type { ExportSummary } from "./types";

export function ExportStatus({ row }: { row: ExportSummary }) {
  return <span className="ex-status"><span className={`dot ${STATUS_MARK[row.status]}`} aria-hidden /> {row.status_label}</span>;
}

/** Up and Down move between the rows; Enter opens the one in focus. */
function moveFocus(e: KeyboardEvent<HTMLUListElement>) {
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
  const all = [...e.currentTarget.querySelectorAll<HTMLElement>(LIST_ROW_SELECTOR)];
  const at = all.indexOf(e.target as HTMLElement);
  if (at < 0) return;
  e.preventDefault();
  all[at + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
}

/** Right panel, top: the exports already made, newest first, with their state in words. */
export function EarlierExports({ code, params, rows, pending, error, search, onSearch, selected, onSelect, onDeleted }: {
  code: string;
  params: URLSearchParams;
  rows: ExportSummary[];
  pending: boolean;
  error: unknown;
  /** The words searched for; null while the search box is closed. */
  search: string | null;
  onSearch: (text: string) => void;
  selected: string | null;
  onSelect: (r: ExportSummary) => void;
  onDeleted: (r: ExportSummary) => void;
}) {
  const { bind, menu } = useContextMenuAt();
  const rowMenu = useExportMenu(code, params, onSelect, onDeleted);
  if (error) return <Alert type="error" showIcon banner title={errorText(error, "exports")} />;
  if (pending) return <div className="ex-pad"><Skeleton active /></div>;
  const words = (search ?? "").trim().toLowerCase();
  const shown = rows.filter((r) =>
    [r.local_id, r.title, r.kind_label, r.audience_label, r.binder_edition?.label].join(" ").toLowerCase().includes(words));
  return (
    <>
      {menu}
      {search !== null && (
        <div className="ex-pad">
          <Input autoFocus allowClear aria-label="Search earlier exports" placeholder="Search earlier exports" value={search}
            onChange={(e) => onSearch(e.target.value)} />
        </div>
      )}
      {shown.length === 0 ? (
        <p className="ex-pad muted">{rows.length ? "No export matches the search." : "No exports yet. What you create is listed here."}</p>
      ) : (
        <ul className={selected ? "ex-list-rows ex-list-rows--short" : "ex-list-rows"} aria-label="Exports" onKeyDown={moveFocus}>
          {shown.map((r) => (
            <li key={r.local_id} data-key={r.local_id} {...bind(() => rowMenu(r))}>
              <ListRow
                withLinks
                selected={selected === r.local_id}
                title={r.title}
                trailing={<ExportStatus row={r} />}
                secondary={
                  <>
                    <RefLink to={exportUrl(code, r.local_id, params)}><span className="id">{r.local_id}</span></RefLink>
                    {` · ${r.audience === "private" ? "Private" : "Court edition"} · ${formatDate(r.frozen_at ?? r.created_at)}`}
                  </>
                }
                onClick={() => onSelect(r)}
              />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
