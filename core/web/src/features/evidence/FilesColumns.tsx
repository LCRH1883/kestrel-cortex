import { CopyOutlined, DisplayIcon, FolderOutlined, MinusOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Dropdown } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState, type ReactNode } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ListRow, StatusChip } from "@caseorg/ui/shell/parts";
import { relevanceLabel } from "./bulkCoding";
import { documentDate, eventsText, FILE_COLUMNS, folderTree, readHidden, type FileColumn } from "./filesTable";
import "./files.css";

const STORE = "cortex.evidence.hiddenColumns";

/** Which Files columns are hidden, kept on this computer. A seam for the shared column chooser (CF1 DataGrid). */
export function useHiddenColumns() {
  const [hidden, setHidden] = useState<FileColumn[]>(() => readHidden(localStorage.getItem(STORE)));
  const toggle = (key: FileColumn) => setHidden((old) => {
    const next = old.includes(key) ? old.filter((k) => k !== key) : [...old, key];
    localStorage.setItem(STORE, JSON.stringify(next));
    return next;
  });
  return { hidden, toggle };
}

export function ColumnsMenu({ hidden, toggle, aside, resetWidths }: ReturnType<typeof useHiddenColumns> & {
  /** Chosen columns left out for now because the table would not fit. */
  aside: FileColumn[];
  resetWidths?: () => void;
}) {
  return (
    <Dropdown trigger={["click"]} popupRender={() => (
      <div className="files-columns" role="group" aria-label="Show columns">
        {FILE_COLUMNS.map((c) => (
          <Checkbox key={c.key} checked={!hidden.includes(c.key)} onChange={() => toggle(c.key)}>
            {c.title}{aside.includes(c.key) && <span className="muted"> · needs a wider window</span>}
          </Checkbox>
        ))}
        {resetWidths && <Button size="small" onClick={resetWidths}>Reset column widths</Button>}
      </div>
    )}>
      <Button size="small" type="text" icon={<DisplayIcon aria-hidden />}>Display</Button>
    </Dropdown>
  );
}

function pages(r: EvidenceRow) {
  if (r.placeholder) return <span className="muted">—</span>;
  const n = r.version?.extraction?.page_count;
  return n ? <span className="num">{n}</span> : <span className="muted">—</span>;
}

/** The review state of a row: a mark and a word, never colour alone. */
function reviewStatus(r: EvidenceRow, relevance?: string) {
  if (r.placeholder) return <StatusChip>Physical item</StatusChip>;
  if (!relevance || relevance === "unreviewed") return <StatusChip>Not reviewed</StatusChip>;
  return <StatusChip tone="ok">{relevanceLabel(relevance)}</StatusChip>;
}

export function fileColumns({ code, hidden, title, status, relevance }: {
  code: string;
  hidden: FileColumn[];
  /** The Title cell (badges, links and flags). */
  title: (r: EvidenceRow) => ReactNode;
  /** The processing cell. */
  status: (r: EvidenceRow) => ReactNode;
  relevance: (label: string) => string | undefined;
}): ColumnsType<EvidenceRow> {
  const all: (ColumnsType<EvidenceRow>[number] & { key: string })[] = [
    { key: "title", title: "Title", render: (_, r) => title(r) },
    {
      key: "date", title: "Date", width: 112,
      render: (_, r) => documentDate(r.details?.document_date, r.details?.date_precision) || <span className="muted">No date yet</span>,
    },
    { key: "type", title: "Type", width: 110, ellipsis: true, render: (_, r) => r.details?.document_type || <span className="muted">—</span> },
    { key: "author", title: "Author", width: 130, ellipsis: true, render: (_, r) => r.details?.author || <span className="muted">—</span> },
    { key: "pages", title: "Pages", width: 64, align: "right", render: (_, r) => pages(r) },
    {
      key: "events", title: "Events", width: 84,
      render: (_, r) => (
        <span onClick={(e) => e.stopPropagation()}>
          <RefLink to={`/c/${code}/chronology?evidence=${encodeURIComponent(r.label)}`}
            title={`Events citing ${r.label}`}>{eventsText(r.events)}</RefLink>
        </span>
      ),
    },
    { key: "status", title: "Status", width: 140, render: (_, r) => reviewStatus(r, relevance(r.label)) },
    { key: "exhibit", title: "Exhibit", width: 80, ellipsis: true, render: (_, r) => r.exhibit || "" },
    { key: "processing", title: "Processing", width: 180, render: (_, r) => status(r) },
    { key: "folder", title: "Folder", width: 160, ellipsis: true, render: (_, r) => r.details?.source_folder || "" },
  ];
  return all.filter((c) => !hidden.includes(c.key as FileColumn));
}

/** Folders layout: the folder tree of uploaded archives with counts; choosing one narrows the table. */
export function FolderTree({ rows, chosen, choose }: {
  rows: EvidenceRow[]; chosen: string | null; choose: (folder: string | null) => void;
}) {
  const tree = folderTree(rows.map((r) => r.details?.source_folder));
  const row = (key: string, name: string, count: number, path: string | null, icon: ReactNode, depth = 0) => (
    <ListRow key={key} className={depth ? `files-depth-${Math.min(depth, 4)}` : undefined} selected={chosen === path}
      aria-pressed={chosen === path} title={<span className="files-folder" title={path || undefined}>{icon}<span>{name}</span></span>}
      trailing={<span className="num muted">{count}</span>}
      onClick={() => choose(chosen === path ? null : path)} />
  );
  const loose = tree.find((n) => !n.path);
  const folders = tree.filter((n) => n.path);
  return (
    <div className="files-tree">
      {row("(all)", "All folders", rows.length, null, <CopyOutlined />)}
      {loose && row("(none)", "Not in a folder", loose.count, "", <MinusOutlined />)}
      {!!folders.length && <hr />}
      {folders.map((n) => row(n.path, n.name, n.count, n.path, <FolderOutlined />, n.depth))}
      {!folders.length && <p className="note">Files that came in an archive or with a folder name are grouped here.</p>}
    </div>
  );
}
