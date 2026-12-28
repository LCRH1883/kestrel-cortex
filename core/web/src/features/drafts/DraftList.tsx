import { Button, Skeleton } from "antd";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { RightOutlined } from "@caseorg/ui/icons";
import { LIST_ROW_SELECTOR, ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, formatTime } from "@caseorg/ui/time/zoneTime";
import { ORIGIN } from "./DraftPanels";
import type { DraftRow } from "./draftsApi";

/** Left: the case's drafts, the archived ones folded at the foot. */
export function DraftList({
  code, rows, archived, loading, selected, filtered, outsideFilters, onClearFilters, noteCount, onOpen, rowMenu, restoring, onRestore,
}: {
  code: string;
  rows: DraftRow[];
  archived: DraftRow[];
  loading: boolean;
  selected?: number;
  filtered: boolean;
  /** The open draft is listed although the filters leave it out. */
  outsideFilters: boolean;
  onClearFilters: () => void;
  noteCount: number;
  onOpen: (id: number) => void;
  /** Wraps a row in its right-click menu. */
  rowMenu: (d: DraftRow, children: ReactNode) => ReactNode;
  restoring: boolean;
  onRestore: (id: number) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  const [showArchived, setShowArchived] = useState(false);
  const openArchived = !!selected && archived.some((d) => d.id === selected);
  useEffect(() => {
    if (openArchived) setShowArchived(true);
  }, [openArchived]);

  // Up and down move between drafts, like the other lists.
  function onListKey(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const buttons = Array.from(listRef.current?.querySelectorAll<HTMLButtonElement>(LIST_ROW_SELECTOR) ?? []);
    if (!buttons.length) return;
    e.preventDefault();
    const at = buttons.findIndex((b) => b === document.activeElement);
    const from = at >= 0 ? at : rows.findIndex((d) => d.id === selected);
    const next = Math.min(buttons.length - 1, Math.max(0, from + (e.key === "ArrowDown" ? 1 : -1)));
    buttons[next].focus();
    const row = rows[next];
    if (row && row.id !== selected) onOpen(row.id);
  }

  return (
    <div className="u4-list">
      {outsideFilters && (
        <div role="status" className="u4-pad">
          Open draft shown outside filters.
          <Button size="small" type="link" onClick={onClearFilters}>Clear filters</Button>
        </div>
      )}
      <div ref={listRef} {...(rows.length && !loading ? { role: "list", "aria-label": `${code} drafts` } : {})} onKeyDown={onListKey}>
        {loading ? (
          <div className="u4-pad"><Skeleton active paragraph={{ rows: 4 }} title={false} /></div>
        ) : rows.length === 0 ? (
          <p className="muted u4-pad">
            {filtered ? "No drafts match these filters." : archived.length > 0
              ? "No drafts in the list. Archived drafts are below."
              : "No drafts yet."}
          </p>
        ) : (
          rows.map((d) => (
            <div role="listitem" key={d.id}>
              {rowMenu(d, <ListRow
                selected={d.id === selected}
                title={d.title}
                trailing={<Format row={d} />}
                secondary={<DraftMeta row={d} />}
                onClick={() => onOpen(d.id)}
              />)}
            </div>
          ))
        )}
      </div>
      {noteCount > 0 && (
        <p className="muted u4-pad u4-notes">
          <Link to={`/c/${encodeURIComponent(code)}/notes`}>{noteCount === 1 ? "1 note" : `${noteCount} notes`}</Link>{" "}
          {noteCount === 1 ? "is" : "are"} under Overview, in Notes.
        </p>
      )}
      {archived.length > 0 && (
        <div className="u4-archived">
          <button type="button" className="u4-archived-toggle" aria-expanded={showArchived} onClick={() => setShowArchived((v) => !v)}>
            <RightOutlined className="u4-archived-chevron" aria-hidden />
            Archived drafts <span className="view-tab-count">{archived.length}</span>
          </button>
          {showArchived && (
            <div role="list" aria-label={`${code} archived drafts`}>
              {archived.map((d) => (
                <div role="listitem" key={d.id}>
                  {rowMenu(d, <ListRow
                    withLinks
                    selected={d.id === selected}
                    title={d.title}
                    meta={<Format row={d} />}
                    secondary={<DraftMeta row={d} />}
                    trailing={
                      !d.restricted && (
                        <Button size="small" type="link" aria-label={`Restore ${d.title} to the list`} disabled={restoring}
                          onClick={() => onRestore(d.id)}>
                          Restore
                        </Button>
                      )
                    }
                    onClick={() => onOpen(d.id)}
                  />)}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Format({ row }: { row: DraftRow }) {
  return <span className="file-tag">{row.format === "docx" ? "DOCX" : "MD"}</span>;
}

function DraftMeta({ row }: { row: DraftRow }) {
  const parts: string[] = [savedWhen(row.updated_at), (ORIGIN[row.origin] ?? row.origin).toLowerCase()];
  if (row.link_count > 0) parts.push(`${row.link_count} source${row.link_count === 1 ? "" : "s"}`);
  return (
    <>
      <span className="num">{parts.join(" · ")}</span>
      {row.restricted && <> <StatusChip tone="bad" title="A source of this draft is not permitted in this case">Not permitted</StatusChip></>}
      {row.approved_use && <> <StatusChip title="Used under your recorded approval">Approved</StatusChip></>}
    </>
  );
}

function savedWhen(iso: string): string {
  const day = formatDate(iso);
  return `Saved ${day === formatDate(Date.now()) ? formatTime(iso) : day}`;
}
