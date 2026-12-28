import { DownloadOutlined, EyeOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Spin } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useRef, useState, type KeyboardEvent } from "react";
import { LIST_ROW_SELECTOR, ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { draftsApi, type RevisionSummary } from "./draftsApi";
import { MarkdownPreview } from "./MarkdownPreview";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { saveFile } from "../downloads/saveFile";

interface Props {
  code: string;
  draftId: number;
  format?: "markdown" | "docx";
  canReopen: boolean;
  onReopen: (text: string, number: number) => void;
  onCopy: (number: number) => void;
}

/** Right panel "History" tab: revisions as rows, the chosen one previewed below with its actions. */
export function RevisionHistory({ code, draftId, format = "markdown", canReopen, onReopen, onCopy }: Props) {
  const word = format === "docx";
  const [selected, setSelected] = useState<number | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const revisions = useQuery({
    queryKey: ["draft-revisions", code, draftId],
    queryFn: () => draftsApi.revisions(code, draftId),
    staleTime: 0,
  });
  const detail = useQuery({
    queryKey: ["draft-revision", code, draftId, selected],
    queryFn: () => draftsApi.revision(code, draftId, selected!),
    enabled: selected != null,
    staleTime: Infinity,
  });
  const { bind, menu } = useContextMenuAt();
  const revisionMenu = (r: RevisionSummary): ContextMenuItem[] => [
    { key: "preview", label: "Preview and actions", icon: <EyeOutlined />, onSelect: () => setSelected(r.number) },
    { type: "divider" },
    {
      key: "download",
      label: `Download .${word ? "docx" : "md"}`,
      icon: <DownloadOutlined />,
      onSelect: () => saveFile(draftsApi.downloadUrl(code, draftId, r.number)),
    },
    ...(word && r.frozen_pdf
      ? [
          {
            key: "pdf",
            label: "Download frozen PDF",
            icon: <DownloadOutlined />,
            onSelect: () => saveFile(draftsApi.pdfUrl(code, draftId, r.number)),
          },
        ]
      : []),
  ];

  if (revisions.isPending) return <div className="u4-pad"><Spin /></div>;
  if (revisions.isError) {
    return <Alert type="error" banner title="Could not load revisions" description={revisions.error.message} />;
  }
  const rows = revisions.data ?? [];

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const buttons = Array.from(listRef.current?.querySelectorAll<HTMLButtonElement>(LIST_ROW_SELECTOR) ?? []);
    if (!buttons.length) return;
    e.preventDefault();
    const at = buttons.findIndex((b) => b === document.activeElement);
    const next = Math.min(buttons.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)));
    buttons[next].focus();
    setSelected(rows[next].number);
  }

  return (
    <>
      <PanelSection title="Revisions" count={rows.length}>
        {menu}
        <div ref={listRef} role="list" aria-label="Revisions" onKeyDown={onKey}>
          {rows.map((r) => (
            <div role="listitem" key={r.number} {...bind(() => revisionMenu(r))}>
              <RevisionRow r={r} active={selected === r.number} onSelect={() => setSelected(r.number)} />
            </div>
          ))}
        </div>
      </PanelSection>
      {selected != null && (
        <PanelSection title={`Revision ${selected}`}>
          {detail.isPending ? (
            <Spin />
          ) : detail.isError ? (
            <Alert type="error" title="Could not load this revision" description={detail.error.message} />
          ) : (
            <>
              <div className="u4-actions">
                <Button
                  type="primary"
                  disabled={detail.data.read_only || !canReopen}
                  onClick={() => onReopen(detail.data.content, selected)}
                >
                  Reopen in editor
                </Button>
                <Button onClick={() => onCopy(selected)} disabled={detail.data.read_only}>
                  Save as a separate {word ? "draft" : "note"}
                </Button>
                <Button
                  icon={<DownloadOutlined />}
                  href={draftsApi.downloadUrl(code, draftId, selected)}
                  download
                  disabled={detail.data.read_only}
                >
                  .{word ? "docx" : "md"}
                </Button>
                {word && detail.data.revision.frozen_pdf && (
                  <Button icon={<DownloadOutlined />} href={draftsApi.pdfUrl(code, draftId, selected)} download>
                    Frozen PDF
                  </Button>
                )}
              </div>
              <p className="muted u4-p">
                {canReopen
                  ? "Reopening loads this revision in the editor. The next save creates a new revision."
                  : word
                    ? "Open the browser editor in Editing mode and finish any pending changes before reopening a revision."
                    : "Finish saving or resolving changes before reopening a revision."}
              </p>
              <div className="u4-rev-preview">
                {word ? (
                  <pre className="word-masked">{detail.data.content}</pre>
                ) : (
                  <MarkdownPreview text={detail.data.content} />
                )}
              </div>
            </>
          )}
        </PanelSection>
      )}
    </>
  );
}

function RevisionRow({ r, active, onSelect }: { r: RevisionSummary; active: boolean; onSelect: () => void }) {
  const flags = [r.is_head ? "Current" : null, r.conflict_of != null ? "Kept from conflict" : null, r.frozen_pdf ? "PDF" : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <ListRow
      selected={active}
      onClick={onSelect}
      title={<span className="num">Rev {r.number}</span>}
      meta={flags ? <span className={r.conflict_of != null ? "u4-amber" : undefined}>{flags}</span> : undefined}
      secondary={
        <span className="num">
          {formatDateTime(r.created_at)} · {r.size.toLocaleString()} bytes
          {r.conflict_of != null && ` · saved while rev ${r.conflict_of} was current`}
        </span>
      }
    />
  );
}
