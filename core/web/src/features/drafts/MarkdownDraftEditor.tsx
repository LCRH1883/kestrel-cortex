import { RecordLinks } from "../links/RecordLinks";
import { CodeOutlined, DownloadOutlined, FilePdfOutlined, FileWordOutlined, PrinterOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Splitter, Tooltip } from "antd";
import { useCallback, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu, type PickOption } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { saveFile } from "../downloads/saveFile";
import {
  clearLocal,
  draftsApi,
  newKey,
  readLocal,
  writeLocal,
  type CreateBlockLinkBody,
  type DraftDetail,
  type LocalCopy,
  type SourceLink,
} from "./draftsApi";
import { MarkdownEditor, type MarkdownEditorHandle } from "./MarkdownEditor";
import { MarkdownPreview } from "./MarkdownPreview";
import { ConflictAlert, RecoveryAlert } from "./DraftAlerts";
import { DraftNotice } from "./draftNotice";
import { DraftTitle } from "./DraftTitle";
import { BlockLinksPanel, DetailsPanel, OutlinePanel } from "./DraftPanels";
import { PanelSlot } from "./panelSlots";
import { ReferencePickerModal, type PickedTarget } from "./ReferencePickerModal";
import { ArchivedLine } from "./ArchiveControls";
import { RestrictionLine } from "./RestrictionBanner";
import { RevisionHistory } from "./RevisionHistory";
import { RichNoteEditor, type RichNoteEditorHandle } from "./RichNoteEditor";
import { CitationLine } from "./cite/CitationLine";
import { CitationSources } from "./cite/CitationSources";
import { useCitationFixes } from "./cite/useCitationFixes";
import { useCitations } from "./cite/useCitations";
import { AuthoritiesPanel } from "./toa/AuthoritiesPanel";
import { useDraftSaving } from "./useDraftSaving";
import { SaveStatus } from "./SaveStatus";

type Layout = "split" | "edit" | "preview";

/** How the Markdown text and its preview share the page. */
const LAYOUTS: PickOption<Layout>[] = [
  { label: "Edit", value: "edit" },
  { label: "Split", value: "split" },
  { label: "Preview", value: "preview" },
];

/** The text links to a saved case or a legislation section. */
const CITES_LAW = /\]\(\/c\/[^/)]+\/(authorities|legislation|law)\b/;

/** The text may name a source. Notes without one are not checked. */
const MAY_CITE = /\/c\/|\b[A-Z0-9]{1,10}-\d|source needed/i;

/** What the Notes screen adds. There the whole note is linked, rather than single paragraphs. */
export interface NoteParts {
  /** A reference to a case item was put in the text. */
  onReference: (url: string) => void;
  /** The way back to the list, first in the header. */
  back: ReactNode;
  /** The note's date, in the header. */
  date: ReactNode;
  /** Show the formatting buttons. */
  formatting: boolean;
  /** What the note is linked to, under its text. */
  foot: ReactNode;
}

export function MarkdownDraftEditor({ code, initial, onReload, note }: {
  code: string;
  initial: DraftDetail;
  onReload: () => void;
  note?: NoteParts;
}) {
  const id = initial.id;
  const { message } = App.useApp();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const editor = useRef<MarkdownEditorHandle>(null);
  const richEditor = useRef<RichNoteEditorHandle>(null);

  // Authoritative editing state lives in refs so timers and async saves never read stale values.
  const textRef = useRef(initial.content);
  const titleRef = useRef(initial.title);
  const [owner] = useState(newKey);
  const [title, setTitle] = useState(initial.title);
  const [preview, setPreview] = useState(initial.content);
  const [links, setLinks] = useState<SourceLink[]>(initial.links);
  const [recovery, setRecovery] = useState<LocalCopy | null>(() => {
    if (initial.read_only) return null;
    const local = readLocal(code, id);
    if (!local) return null;
    if (local.text === initial.content && local.title === initial.title) {
      clearLocal(code, id, local.owner);
      return null;
    }
    return local;
  });
  const [mode, setMode] = useState<"rich" | "markdown">("rich");
  const [view, setView] = useState<Layout>("split");
  const [blockLinkModalOpen, setBlockLinkModalOpen] = useState(false);

  const blockLinksQ = useQuery({
    queryKey: ["draft-block-links", code, id],
    queryFn: () => draftsApi.blockLinks(code, id),
    staleTime: 10_000,
  });

  const addBlockLink = useMutation({
    mutationFn: (body: CreateBlockLinkBody) => draftsApi.createBlockLink(code, id, body),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["draft-block-links", code, id] });
      message.success("Block linked");
    },
    onError: (err) => message.error(`Could not link block: ${err instanceof Error ? err.message : err}`),
  });

  const removeBlockLink = useMutation({
    mutationFn: (linkId: number) => draftsApi.deleteBlockLink(code, id, linkId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["draft-block-links", code, id] });
      message.success("Block link removed");
    },
    onError: (err) => message.error(`Could not remove block link: ${err instanceof Error ? err.message : err}`),
  });

  const handleCreateBlockLink = useCallback(
    async (target: PickedTarget, excerpt: string) => {
      await addBlockLink.mutateAsync({
        block_excerpt: excerpt,
        target_kind: target.target_kind,
        target_ref: target.target_ref,
        target_label: target.target_label,
        target_url: target.target_url,
      });
    },
    [addBlockLink],
  );

  const { state, saving, copyRevision, makeMineLatest } = useDraftSaving<string>(code, initial, {
    current: () => ({ value: textRef.current, title: titleRef.current }),
    capture: async (edit) => String(edit.value),
    submit: (content, title, parent_revision, idempotency_key) =>
      draftsApi.save(code, id, { content, title, parent_revision, idempotency_key }),
    clear: () => clearLocal(code, id, owner),
    onSaved: (draft) => setLinks(draft.links),
  });

  const schedule = useCallback(() => {
    saving.changed();
    if (saving.busy()) {
      writeLocal(code, id, { text: textRef.current, title: titleRef.current, base: saving.base, at: Date.now(), owner });
    }
  }, [code, id, owner, saving]);

  const onText = useCallback(
    (text: string) => {
      textRef.current = text;
      setPreview(text);
      schedule();
    },
    [schedule],
  );

  /** Replace the editor text (restore, reopen, load latest). */
  const replaceText = useCallback((text: string) => {
    textRef.current = text;
    setPreview(text);
    if (richEditor.current) {
      richEditor.current.setText(text);
    } else {
      editor.current?.setText(text); // triggers onText -> schedule when it differs
    }
  }, []);

  // ---- recovery and conflicts

  function restoreLocal() {
    if (!recovery) return;
    saving.setBase(recovery.base); // a stale base becomes a kept conflict branch, never an overwrite
    titleRef.current = recovery.title;
    setTitle(recovery.title);
    setRecovery(null);
    replaceText(recovery.text);
    schedule();
  }

  function discardLocal() {
    clearLocal(code, id, recovery?.owner);
    setRecovery(null);
  }

  async function loadLatest() {
    try {
      showServerDraft(await draftsApi.get(code, id));
    } catch (err) {
      message.error(`Could not load the latest revision: ${err instanceof Error ? err.message : err}`);
    }
  }

  /** Put a revision the server just acknowledged as head into the editor (load latest, table inserted). */
  function showServerDraft(latest: DraftDetail) {
    if (!saving.active) return;
    if (saving.busy() && !saving.unchangedConflict()) {
      message.warning("Your latest edits are still open. Check the revision history for the server changes.");
      return;
    }
    titleRef.current = latest.title;
    textRef.current = latest.content;
    saving.reset(latest.revision);
    setTitle(latest.title);
    setLinks(latest.links);
    replaceText(latest.content);
    queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
  }

  // ---- render

  async function wordCopy() {
    try {
      const copy = await draftsApi.convertToWord(code, id, saving.base);
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      message.success(`Word copy created: ${copy.title}`);
      if (saving.canLeaveAfterCopy()) navigate(`/c/${code}/drafts/${copy.id}`);
    } catch (err) {
      message.error(`Could not create a Word copy: ${err instanceof Error ? err.message : err}`);
    }
  }

  function jumpTo(line: number) {
    if (mode === "rich") {
      richEditor.current?.revealLine(line);
      return;
    }
    if (view === "preview") {
      setView("split");
      // The editor mounts on the next render.
      requestAnimationFrame(() => requestAnimationFrame(() => editor.current?.revealLine(line)));
    } else {
      editor.current?.revealLine(line);
    }
  }

  const readOnly = initial.read_only;
  const saved = state.kind === "clean" || state.kind === "saved";
  const citations = useCitations(code, id, saving.base, {
    enabled: !note || links.length > 0 || MAY_CITE.test(preview), unsaved: !saved,
  });
  const fixes = useCitationFixes(code, id, citations, { unsaved: !saved, onFixed: showServerDraft });
  const editorPane = (
    <MarkdownEditor
      ref={editor}
      // Read at mount only: after Preview-only or Rich mode, the editor comes back with the current text.
      initial={textRef.current}
      onChange={onText}
      label={`Text of ${title} (Markdown)`}
      readOnly={readOnly}
    />
  );
  const previewPane = <MarkdownPreview text={preview} />;

  function changeTitle(next: string) {
    setTitle(next);
    titleRef.current = next;
    schedule();
  }

  const actions = (
    <>
      {state.kind === "failed" && <Button onClick={() => void saving.save()}>Retry save</Button>}
      {mode === "markdown" && <PickMenu label="Layout" value={view} onChange={setView} options={LAYOUTS} />}
      <MoreMenu
        label={`More actions for ${title || "this note"}`}
        items={[
          {
            key: "mode",
            label: mode === "rich" ? "Edit as Markdown" : "Back to rich text",
            icon: <CodeOutlined />,
            onSelect: () => setMode(mode === "rich" ? "markdown" : "rich"),
          },
          {
            key: "print",
            label: "Print…",
            icon: <PrinterOutlined />,
            disabled: mode !== "rich",
            reason: "Go back to rich text to print the note as it reads",
            onSelect: () => window.print(),
          },
          {
            key: "pdf",
            label: "Export PDF",
            icon: <FilePdfOutlined />,
            disabled: readOnly,
            reason: "Read-only while a source is not permitted here",
            onSelect: () => saveFile(draftsApi.exportPdfUrl(code, id)),
          },
        ]}
      />
    </>
  );

  const authorities = (!note || CITES_LAW.test(preview)) && (
    <AuthoritiesPanel
      code={code}
      draftId={id}
      revision={saving.base}
      format={initial.format}
      insertBlocked={
        readOnly
          ? "Read-only while a source is not permitted here"
          : !saved
            ? "Wait for the note to save: the table is added to the saved revision"
            : null
      }
      onInserted={showServerDraft}
      onReload={() => void loadLatest()}
    />
  );

  return (
    <div className="draft-editor" data-draft={id}>
      {note ? (
        <PageHeader title={<span className="note-page-name">{title || "Note"}</span>} name={title} lead={note.back} sub={note.date}
          actions={<><SaveStatus state={state} quiet />{actions}</>} />
      ) : (
        <PageHeader
          title={<DraftTitle label="Note title" value={title} disabled={readOnly || !!recovery} onChange={changeTitle} />}
          name={title}
          sub={<span className="u4-head-sub"><SaveStatus state={state} /><RecordLinks code={code} source={`draft:${id}`} /></span>}
          actions={actions}
        />
      )}

      <RestrictionLine draft={initial} />
      <ArchivedLine code={code} draft={initial} />
      <DraftNotice code={code} id={initial.id} />

      {recovery && (
        <RecoveryAlert word={false} at={recovery.at} base={recovery.base} current={initial.revision.number}
          onRestore={restoreLocal} onDiscard={discardLocal} />
      )}
      {state.kind === "conflict" && (
        <ConflictAlert
          word={false}
          conflict={state.conflict}
          onKeepCopy={() => void copyRevision(state.conflict.saved_revision, "conflict")}
          onLoadLatest={() => void loadLatest()}
          onMakeLatest={() => makeMineLatest(state.conflict.head_revision)}
        />
      )}

      {note && (
        <Input aria-label="Note title" placeholder="Title" value={title} maxLength={300} disabled={readOnly || !!recovery}
          variant="borderless" className="note-page-title" onChange={(e) => changeTitle(e.target.value)} />
      )}
      <div className="draft-body" inert={!!recovery}>
        {mode === "rich" ? (
          <RichNoteEditor
            ref={richEditor}
            code={code}
            draftId={id}
            title={title}
            initial={textRef.current}
            onChange={onText}
            compact={!!note}
            toolbar={!note || note.formatting}
            onCreateBlockLink={note ? undefined : handleCreateBlockLink}
            onReference={note?.onReference}
            label={`Text of ${title}`}
            readOnly={readOnly}
          />
        ) : (
          <Splitter>
            {view !== "preview" && (
              <Splitter.Panel min={280}>
                <div className="draft-pane">{editorPane}</div>
              </Splitter.Panel>
            )}
            {view !== "edit" && (
              <Splitter.Panel min={240}>
                <div className="draft-pane draft-preview-pane" aria-label="Preview">
                  {previewPane}
                </div>
              </Splitter.Panel>
            )}
          </Splitter>
        )}
      </div>

      {!note && <CitationLine citations={citations} />}
      {note?.foot}

      <PanelSlot name="sources">
        <>
          {(!note || !!links.length || !!citations.check?.total) && (
            <CitationSources code={code} links={links} citations={citations} fixes={readOnly ? undefined : fixes}
              onShow={(row) => row.line && jumpTo(row.line)}>
              {authorities}
            </CitationSources>
          )}
          {note && !links.length && !citations.check?.total && authorities}
          {(!note || !!blockLinksQ.data?.length) && (
            <BlockLinksPanel
              links={blockLinksQ.data ?? []}
              readOnly={readOnly}
              onAdd={() => setBlockLinkModalOpen(true)}
              onDelete={(linkId) => removeBlockLink.mutate(linkId)}
            />
          )}
        </>
      </PanelSlot>
      <PanelSlot name="history">
        <RevisionHistory
          code={code}
          draftId={id}
          canReopen={saved && !readOnly && !recovery}
          onReopen={(text, n) => {
            if (saving.busy()) return;
            replaceText(text);
            schedule(); // Preview-only mode has no mounted editor to emit a change.
            message.info(`Revision ${n} is in the editor; it saves as a new revision.`);
          }}
          onCopy={(n) => void copyRevision(n)}
        />
      </PanelSlot>
      <PanelSlot name="details">
        <DetailsPanel
          code={code}
          draft={initial}
          revision={saving.base}
          links={links}
          onChanged={onReload}
          actions={
            readOnly ? (
              <span className="muted">Read-only while a source is not permitted here.</span>
            ) : (
              <>
                <Tooltip title={saved ? "Make a separate Word draft from the saved revision (source links travel with it)" : "Save first"}>
                  <Button icon={<FileWordOutlined />} onClick={() => void wordCopy()} disabled={!saved}>
                    Convert to Word copy
                  </Button>
                </Tooltip>
                <Button
                  icon={<DownloadOutlined />}
                  href={draftsApi.downloadUrl(code, id, saving.base)}
                  download
                  aria-label="Download .md: the saved revision as Markdown"
                >
                  Download .md
                </Button>
                <Button
                  icon={<FilePdfOutlined />}
                  href={draftsApi.exportPdfUrl(code, id)}
                  download
                  aria-label="Export PDF of the current revision"
                >
                  Export PDF
                </Button>
              </>
            )
          }
        />
      </PanelSlot>
      <PanelSlot name="outline">
        {(!note || /^#{1,6} /m.test(preview)) && <OutlinePanel text={preview} onJump={jumpTo} />}
      </PanelSlot>

      <ReferencePickerModal
        code={code}
        open={blockLinkModalOpen}
        mode="block-link"
        initialExcerpt={richEditor.current?.getCurrentBlockText() || title}
        onClose={() => setBlockLinkModalOpen(false)}
        onSelect={(target, excerpt) => void handleCreateBlockLink(target, excerpt)}
      />
    </div>
  );
}
