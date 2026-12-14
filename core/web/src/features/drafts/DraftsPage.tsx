import {
  DownOutlined,
  FileTextOutlined,
  FileWordOutlined,
  ImportOutlined,
  InboxOutlined,
  PlusOutlined,
  RightOutlined,
  SnippetsOutlined,
} from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Dropdown, Result, Skeleton, Space, Tooltip } from "antd";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { LIST_ROW_SELECTOR, ListRow } from "@caseorg/ui/shell/parts";
import { Workspace, type PanelTab } from "@caseorg/ui/shell/Workspace";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { ARCHIVE_CONFIRM, useSetArchived } from "./ArchiveControls";
import { useFileDropTarget } from "../evidence/fileDropTarget";
import { openInDefaultApp } from "../settings/desktopBridge";
import { draftMenuItems, focusTitleOf } from "./draftMenus";
import { DraftEditor } from "./DraftEditor";
import { ORIGIN } from "./DraftPanels";
import { draftsApi, saveDocx, type DraftRow } from "./draftsApi";
import { FromSourceModal } from "./FromSourceModal";
import { SlotProvider, SlotTarget, type RightTab } from "./panelSlots";
import "./drafts.css";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { formatDate, formatTime } from "@caseorg/ui/time/zoneTime";

/** Notes and drafts: notes (left) · editor (centre) · sources, history, details, outline (right). */
export function DraftsPage() {
  const { code = "", draftId } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const list = useQuery({ queryKey: ["drafts", code], queryFn: () => draftsApi.list(code), enabled: !!proceeding });
  const selected = draftId ? Number(draftId) : undefined;
  // Archived notes are hidden from the list above; they are listed (and restored) from the foot of it.
  const archived = useQuery({
    queryKey: ["drafts", code, "archived"],
    queryFn: () => draftsApi.listArchived(code),
    enabled: !!proceeding,
  });
  const [showArchived, setShowArchived] = useState(false);
  const setArchived = useSetArchived(code);
  const openArchived = !!selected && !!archived.data?.some((d) => d.id === selected);
  useEffect(() => {
    if (openArchived) setShowArchived(true);
  }, [openArchived]);

  const [fromSourceOpen, setFromSourceOpen] = useState(false);
  const [rightTab, setRightTab] = useState<RightTab>("sources");
  const [reveal, setReveal] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  // Open the most recently saved note when the case's notes are entered without one. Only once per case: after
  // that an empty centre is the user's own doing (e.g. the rail link) and is left alone.
  const settled = useRef<string>(undefined);
  useEffect(() => {
    if (selected) settled.current = code;
    if (settled.current === code || !list.data?.length) return;
    settled.current = code;
    const latest = list.data.reduce((a, b) => (Date.parse(b.updated_at) > Date.parse(a.updated_at) ? b : a));
    navigate(`/c/${code}/drafts/${latest.id}`, { replace: true });
  }, [selected, list.data, code, navigate]);

  const openTab = useCallback((name: RightTab) => {
    setRightTab(name);
    setReveal((n) => n + 1);
  }, []);

  const opened = (doc: { id: number }) => {
    queryClient.invalidateQueries({ queryKey: ["drafts", code] });
    navigate(`/c/${code}/drafts/${doc.id}`);
  };
  const create = useMutation({
    mutationFn: (format: "markdown" | "docx") =>
      draftsApi.createBlank(code, format === "docx" ? "Untitled draft" : "Untitled note", format),
    onSuccess: opened,
    onError: (err) => message.error(`Could not create a note: ${err.message}`),
  });
  const importWord = useMutation({
    mutationFn: (file: File) => draftsApi.importDocx(code, file),
    onSuccess: opened,
    onError: (err) => message.error(`Could not import the Word file: ${err.message}`),
  });

  // Word files dropped on Notes become notes; anything else is not a note.
  useFileDropTarget({
    title: "Import Word files as notes",
    detail: "Each .docx becomes a note. Other files are not imported here.",
    onFiles: (files) => {
      const docx = files.filter((f) => /\.docx$/i.test(f.name));
      for (const f of docx) importWord.mutate(f);
      if (docx.length < files.length)
        void message.warning("Only Word (.docx) files can become notes. Import other files as evidence.");
    },
  });

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const rows = list.data ?? [];
  const archivedRows = archived.data ?? [];
  const current = rows.find((d) => d.id === selected) ?? archivedRows.find((d) => d.id === selected);

  // ↑/↓ move between notes, like the other lists.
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
    if (row && row.id !== selected) navigate(`/c/${code}/drafts/${row.id}`);
  }

  const copy = (text: string, what: string) => sharedCopy(message, text, what);
  const open = (id: number) => id !== selected && navigate(`/c/${code}/drafts/${id}`);
  const openInApp = (d: DraftRow) => {
    const rev = d.head_revision;
    if (!rev || d.restricted) return;
    const ext = d.format === "docx" ? "docx" : "md";
    const safeTitle = (d.title || `draft-${d.id}`).replace(/[^\w.-]+/g, "_");
    const filename = safeTitle.endsWith(`.${ext}`) ? safeTitle : `${safeTitle}.${ext}`;
    let parentRev = rev;

    void openInDefaultApp({
      url: draftsApi.downloadUrl(code, d.id, rev),
      filename,
      editable: true,
      editKey: `draft-${code}-${d.id}`,
      onSaveBack: async (blob, _filename, key) => {
        const revision = { parent_revision: parentRev, idempotency_key: key };
        const out = d.format === "docx"
          ? await saveDocx(code, d.id, { ...revision, file: blob })
          : await draftsApi.save(code, d.id, { ...revision, content: await blob.text() });
        void queryClient.invalidateQueries({ queryKey: ["drafts", code] });
        void queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, d.id] });
        // A refetch would remount the in-app editor, potentially discarding newer edits.
        void queryClient.invalidateQueries({ queryKey: ["draft", code, d.id], refetchType: "none" });
        if (out.kind === "conflict") {
          throw new ApiError(409, "Draft changed elsewhere. Your revision was kept. Review history before reopening.");
        }
        parentRev = out.draft.revision.number;
      },
      onSaveStatus: (st) => {
        if (st.ok) message.success(`Saved changes from default app back to "${d.title}" (rev ${parentRev})`);
        else message.error(st.message, st.retrying ? 5 : 0);
      },
    })
      .then((res) =>
        message.success(
          res.editable
            ? `Opened "${d.title}" in default app — saves sync back automatically`
            : `Opened "${d.title}"`,
        ),
      )
      .catch((err: unknown) =>
        message.error(err instanceof Error ? err.message : "Could not open draft in default app"),
      );
  };

  // Right-click, Shift+F10 or "⋯" on a note: the note's own actions (Details tab), from the list.
  const rowMenu = (d: DraftRow, children: ReactNode) => (
    <ContextMenu
      className="u4-row-menu"
      label={`Actions for ${d.title}`}
      items={() =>
        draftMenuItems(code, d, {
          open: () => open(d.id),
          openInDefaultApp: () => openInApp(d),
          rename: () => {
            open(d.id);
            focusTitleOf(d.id);
          },
          archive: () =>
            modal.confirm({
              ...ARCHIVE_CONFIRM,
              icon: <InboxOutlined />,
              onOk: () => setArchived.mutateAsync({ id: d.id, archived: true }).catch(() => undefined),
            }),
          restore: () => setArchived.mutate({ id: d.id, archived: false }),
          copy,
          busy: setArchived.isPending,
        })
      }
    >
      {children}
    </ContextMenu>
  );

  const busy = create.isPending || importWord.isPending;
  const headerActions = (
    <>
      <Space.Compact size="small">
        <Tooltip title="New Markdown note">
          <Button
            size="small"
            type="primary"
            icon={<PlusOutlined />}
            loading={busy}
            aria-label="New note"
            onClick={() => create.mutate("markdown")}
          >
            New
          </Button>
        </Tooltip>
        <Dropdown
          trigger={["click"]}
          menu={{
            items: [
              { key: "md", icon: <FileTextOutlined />, label: "Markdown note", onClick: () => create.mutate("markdown") },
              { key: "docx", icon: <FileWordOutlined />, label: "Word draft", onClick: () => create.mutate("docx") },
              { key: "src", icon: <SnippetsOutlined />, label: "From a source…", onClick: () => setFromSourceOpen(true) },
              { key: "import", icon: <ImportOutlined />, label: "Import a Word file…", onClick: () => fileInput.current?.click() },
            ],
          }}
        >
          <Button size="small" type="primary" icon={<DownOutlined />} aria-label="More ways to start a note" />
        </Dropdown>
      </Space.Compact>
      <Tooltip title="New note from a source passage or page">
        {/* Icon only so the panel title keeps its room at 14px; also in the New menu. */}
        <Button size="small" type="text" icon={<SnippetsOutlined />} aria-label="New note from a source" onClick={() => setFromSourceOpen(true)} />
      </Tooltip>
    </>
  );

  const archivedSection = archivedRows.length > 0 && (
    <div className="u4-archived">
      <button
        type="button"
        className="u4-archived-toggle"
        aria-expanded={showArchived}
        onClick={() => setShowArchived((v) => !v)}
      >
        <RightOutlined className="u4-archived-chevron" aria-hidden />
        Archived <span className="num">({archivedRows.length})</span>
      </button>
      {showArchived && (
        <div role="list" aria-label={`${code} archived notes`}>
          {archivedRows.map((d) => (
            <div role="listitem" key={d.id}>
              {rowMenu(d, <ListRow
                withLinks
                selected={d.id === selected}
                title={d.title}
                meta={<span className="u4-format">{d.format === "docx" ? "Word" : "MD"}</span>}
                secondary={<NoteMeta row={d} />}
                trailing={
                  !d.restricted && (
                    <Button
                      size="small"
                      type="link"
                      aria-label={`Restore ${d.title} to the notes list`}
                      disabled={setArchived.isPending}
                      onClick={() => setArchived.mutate({ id: d.id, archived: false })}
                    >
                      Restore
                    </Button>
                  )
                }
                onClick={() => navigate(`/c/${code}/drafts/${d.id}`)}
              />)}
            </div>
          ))}
        </div>
      )}
    </div>
  );

  const notesList = (
    <>
      <div ref={listRef} role="list" aria-label={`${code} notes`} onKeyDown={onListKey}>
        <input
          ref={fileInput}
          type="file"
          accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          hidden
          aria-label="Word file to import"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) importWord.mutate(f);
            e.target.value = "";
          }}
        />
        {list.isPending ? (
          <div style={{ padding: 12 }}>
            <Skeleton active paragraph={{ rows: 4 }} title={false} />
          </div>
        ) : rows.length === 0 ? (
          <p className="muted u4-pad">
            {archivedRows.length > 0
              ? "No notes in the list. Archived notes are below."
              : "No notes yet. Start one here, or use Extract to note from a passage in the reader."}
          </p>
        ) : (
          rows.map((d) => (
            <div role="listitem" key={d.id}>
              {rowMenu(d, <ListRow
                selected={d.id === selected}
                title={d.title}
                meta={<span className="u4-format">{d.format === "docx" ? "Word" : "MD"}</span>}
                secondary={<NoteMeta row={d} />}
                onClick={() => navigate(`/c/${code}/drafts/${d.id}`)}
              />)}
            </div>
          ))
        )}
      </div>
      {archivedSection}
    </>
  );

  const markdown = current ? current.format === "markdown" : false;
  const none = "Choose a note to see this.";
  const tabs: PanelTab[] = [
    { key: "sources", label: "Sources", children: selected ? <SlotTarget name="sources" empty="Loading…" /> : <Empty text={none} /> },
    { key: "history", label: "History", children: selected ? <SlotTarget name="history" empty="Loading…" /> : <Empty text={none} /> },
    { key: "details", label: "Details", children: selected ? <SlotTarget name="details" empty="Loading…" /> : <Empty text={none} /> },
  ];
  if (markdown) tabs.push({ key: "outline", label: "Outline", children: <SlotTarget name="outline" empty="Loading…" /> });
  const activeTab = tabs.some((t) => t.key === rightTab) ? rightTab : "sources";

  return (
    <SlotProvider openTab={openTab}>
      <Workspace
        id="drafts"
        reveal={{ right: reveal || undefined }}
        left={{
          label: "Notes",
          title: (
            <>
              Notes <span className="muted num">{rows.length || ""}</span>
            </>
          ),
          extra: headerActions,
          content: notesList,
        }}
        right={{
          label: "Note details",
          tabs,
          activeTab,
          onTabChange: (k) => setRightTab(k as RightTab),
        }}
      >
        {selected ? (
          <DraftEditor key={`${code}:${selected}`} code={code} draftId={selected} />
        ) : (
          <p className="muted u4-centre-empty">Choose a note on the left, or start a new one.</p>
        )}
      </Workspace>
      <FromSourceModal code={code} open={fromSourceOpen} onClose={() => setFromSourceOpen(false)} onCreated={opened} />
    </SlotProvider>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="muted u4-pad">{text}</p>;
}

function NoteMeta({ row }: { row: DraftRow }) {
  const parts: string[] = [fmtWhen(row.updated_at), ORIGIN[row.origin] ?? row.origin];
  if (row.link_count > 0) parts.push(`${row.link_count} source${row.link_count === 1 ? "" : "s"}`);
  return (
    <>
      {row.restricted && (
        <span className="u4-flag" title="A source of this note is not permitted in this proceeding">
          <span className="dot u4-dot-bad" aria-hidden /> Not permitted ·{" "}
        </span>
      )}
      {row.approved_use && (
        <span className="u4-flag" title="Used under your recorded approval">
          <span className="dot" aria-hidden /> Approved ·{" "}
        </span>
      )}
      <span className="num">{parts.join(" · ")}</span>
    </>
  );
}

export function fmtWhen(iso: string): string {
  const sameDay = formatDate(iso) === formatDate(Date.now());
  return sameDay ? `Saved ${formatTime(iso)}` : `Saved ${formatDate(iso)}`;
}
