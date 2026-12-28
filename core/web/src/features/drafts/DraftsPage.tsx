import { keepOpenRow } from "../keepOpenRow";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { FileTextOutlined, FileWordOutlined, ImportOutlined, InboxOutlined, PlusOutlined, SnippetsOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Result } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace, type PanelTab } from "@caseorg/ui/shell/Workspace";
import { ContextMenu } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ARCHIVE_CONFIRM, useSetArchived } from "./ArchiveControls";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";
import { useFileDropTarget } from "../evidence/fileDropTarget";
import { isDesktopApp, openInDefaultApp } from "../settings/desktopBridge";
import { draftMenuItems, focusTitleOf } from "./draftMenus";
import { DraftEditor } from "./DraftEditor";
import { DraftList } from "./DraftList";
import { isNote } from "./isNote";
import { ORIGIN } from "./DraftPanels";
import { draftsApi, saveDocx, type DraftRow } from "./draftsApi";
import { FromSourceModal } from "./FromSourceModal";
import { SlotProvider, SlotTarget, type RightTab } from "./panelSlots";
import "./drafts.css";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

/** Drafts: Word drafts and drafted documents (left) · editor (centre) · sources, history, details (right). Notes have
 * their own screen (Overview → Notes); a note's old address here leads there. */
export function DraftsPage() {
  const { code = "", draftId } = useParams();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const list = useQuery({ queryKey: ["drafts", code], queryFn: () => draftsApi.list(code), enabled: !!proceeding });
  const drafts = useMemo(() => list.data?.filter((d) => !isNote(d)), [list.data]);
  const noteCount = (list.data?.length ?? 0) - (drafts?.length ?? 0);
  const notes = useNoteWindow();
  const selected = draftId ? Number(draftId) : undefined;
  // Archived notes are hidden from the list above; they are listed (and restored) from the foot of it.
  const archived = useQuery({
    queryKey: ["drafts", code, "archived"],
    queryFn: () => draftsApi.listArchived(code),
    enabled: !!proceeding,
  });
  const setArchived = useSetArchived(code);

  const [fromSourceOpen, setFromSourceOpen] = useState(false);
  const [rightTab, setRightTab] = useState<RightTab>("sources");
  const [reveal, setReveal] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);

  // Open the most recently saved note when the case's notes are entered without one. Only once per case: after
  // that an empty centre is the user's own doing (e.g. the rail link) and is left alone.
  const settled = useRef<string>(undefined);
  useEffect(() => {
    if (selected) settled.current = code;
    if (settled.current === code || !drafts?.length) return;
    settled.current = code;
    const latest = drafts.reduce((a, b) => (Date.parse(b.updated_at) > Date.parse(a.updated_at) ? b : a));
    navigate(`/c/${code}/drafts/${latest.id}`, { replace: true });
  }, [selected, drafts, code, navigate]);

  const openTab = useCallback((name: RightTab) => {
    setRightTab(name);
    setReveal((n) => n + 1);
  }, []);

  const opened = (doc: { id: number }) => {
    queryClient.invalidateQueries({ queryKey: ["drafts", code] });
    navigate(`/c/${code}/drafts/${doc.id}`);
  };
  const create = useMutation({
    mutationFn: () => draftsApi.createBlank(code, "Untitled draft", "docx"),
    onSuccess: opened,
    onError: (err) => message.error(`Could not create a draft: ${err.message}`),
  });
  const importWord = useMutation({
    mutationFn: (file: File) => draftsApi.importDocx(code, file),
    onSuccess: opened,
    onError: (err) => message.error(`Could not import the Word file: ${err.message}`),
  });

  // Word files dropped here become drafts; anything else is not a draft.
  useFileDropTarget({
    title: "Import Word files as drafts",
    detail: "Each .docx becomes a draft. Other files are not imported here.",
    onFiles: (files) => {
      const docx = files.filter((f) => /\.docx$/i.test(f.name));
      for (const f of docx) importWord.mutate(f);
      if (docx.length < files.length)
        void message.warning("Only Word (.docx) files can become drafts. Import other files as evidence.");
    },
  });

  const tools = useListTools(drafts ?? [], {
    Title: d => d.title, Updated: d => d.updated_at, Format: d => d.format, Origin: d => ORIGIN[d.origin] ?? d.origin,
  }, "notes");

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const rows = keepOpenRow(drafts ?? [], tools.rows, d => d.id === selected);
  const archivedRows = (archived.data ?? []).filter((d) => !isNote(d));
  const current = list.data?.find((d) => d.id === selected) ?? archivedRows.find((d) => d.id === selected);

  const copy = (text: string, what: string) => sharedCopy(message, text, what);
  const open = (id: number) => id !== selected && navigate(`/c/${code}/drafts/${id}`);
  const openInApp = async (d: Pick<DraftRow, "id" | "title" | "format" | "head_revision" | "restricted">) => {
    const rev = d.head_revision;
    if (!rev || d.restricted) return;
    const ext = d.format === "docx" ? "docx" : "md";
    const safeTitle = (d.title || `draft-${d.id}`).replace(/[^\w.-]+/g, "_");
    const filename = safeTitle.endsWith(`.${ext}`) ? safeTitle : `${safeTitle}.${ext}`;
    let parentRev = rev;

    await openInDefaultApp({
      url: draftsApi.downloadUrl(code, d.id, rev),
      filename,
      editable: true,
      preferWord: d.format === "docx",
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
        message.error(err instanceof Error ? err.message : typeof err === "string" ? err : "Could not open draft in default app"),
      );
  };

  const openWordDraft = async (id: number) => {
    try {
      const draft = await draftsApi.get(code, id);
      if (draft.read_only || draft.uses.export_private?.allowed === false) {
        message.error("Private download is blocked for this draft.");
        return;
      }
      await openInApp({ ...draft, head_revision: draft.revision.number, restricted: draft.read_only });
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Could not open the Word draft");
    }
  };

  // Right-click, Shift+F10 or "⋯" on a note: the note's own actions (Details tab), from the list.
  const rowMenu = (d: DraftRow, children: ReactNode) => (
    <ContextMenu
      className="u4-row-menu"
      label={`Actions for ${d.title}`}
      items={() =>
        draftMenuItems(code, d, {
          open: () => open(d.id),
          openInDefaultApp: d.format === "docx"
            ? (isDesktopApp() ? () => void openWordDraft(d.id) : undefined)
            : () => void openInApp(d),
          rename: () => {
            if (d.format === "docx") navigate(`/c/${code}/drafts/${d.id}?word=edit`);
            else open(d.id);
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
      <MoreMenu
        label="New draft"
        className="pick--line"
        items={[
          { key: "docx", icon: <FileWordOutlined />, label: "Word draft", disabled: busy, onSelect: () => create.mutate() },
          { key: "note", icon: <FileTextOutlined />, label: "Note…", onSelect: () => notes?.newNote({ code }) },
          { key: "src", icon: <SnippetsOutlined />, label: "From a source…", onSelect: () => setFromSourceOpen(true) },
          { key: "import", icon: <ImportOutlined />, label: "Import a Word file…", disabled: busy, onSelect: () => fileInput.current?.click() },
        ]}
      >
        <PlusOutlined aria-hidden /> <span className="pick-value">New</span>
      </MoreMenu>
      {tools.controls}
    </>
  );

  const go = (id: number) => navigate(`/c/${code}/drafts/${id}`);
  const draftsList = (
    <>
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
      <DraftList
        code={code}
        rows={rows}
        archived={archivedRows}
        loading={list.isPending}
        selected={selected}
        filtered={tools.active}
        outsideFilters={rows !== tools.rows}
        onClearFilters={tools.clearFilters}
        noteCount={noteCount}
        onOpen={go}
        rowMenu={rowMenu}
        restoring={setArchived.isPending}
        onRestore={(id) => setArchived.mutate({ id, archived: false })}
      />
    </>
  );

  const markdown = current ? current.format === "markdown" : false;
  const tabs: PanelTab[] = [
    { key: "sources", label: "Sources", children: <SlotTarget name="sources" empty="Loading…" /> },
    { key: "history", label: "History", children: <SlotTarget name="history" empty="Loading…" /> },
    { key: "details", label: "Details", children: <SlotTarget name="details" empty="Loading…" /> },
  ];
  if (markdown) tabs.push({ key: "outline", label: "Outline", children: <SlotTarget name="outline" empty="Loading…" /> });
  const activeTab = tabs.some((t) => t.key === rightTab) ? rightTab : "sources";

  return (
    <SlotProvider openTab={openTab}>
      <Workspace
        id="drafts"
        reveal={{ right: reveal || undefined }}
        left={{
          label: "Drafts",
          title: (
            <>
              Drafts {rows.length > 0 && <span className="view-tab-count">{rows.length}</span>}
            </>
          ),
          extra: headerActions,
          content: draftsList,
        }}
        right={selected ? {
          label: "Draft details",
          tabs,
          activeTab,
          onTabChange: (k) => setRightTab(k as RightTab),
        } : undefined}
      >
        {selected ? (
          <DraftEditor key={`${code}:${selected}`} code={code} draftId={selected} onOpenWord={openWordDraft} />
        ) : (
          <EmptyState icon={<FileWordOutlined />} title={rows.length ? "Choose a draft on the left" : "No drafts yet"}
            actions={rows.length === 0 && list.isSuccess && <>
              <Button type="primary" icon={<PlusOutlined />} loading={create.isPending} onClick={() => create.mutate()}>New Word draft</Button>
              <Button icon={<ImportOutlined />} loading={importWord.isPending} onClick={() => fileInput.current?.click()}>Import a Word file</Button>
            </>}>
            {rows.length ? undefined : "Write in Word or here. Each save is kept as its own version."}
          </EmptyState>
        )}
      </Workspace>
      <FromSourceModal code={code} open={fromSourceOpen} onClose={() => setFromSourceOpen(false)} onCreated={opened} />
    </SlotProvider>
  );
}
