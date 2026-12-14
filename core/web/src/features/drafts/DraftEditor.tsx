import { RecordLinks } from "../links/RecordLinks";
import { DownloadOutlined, FilePdfOutlined, FileWordOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Result, Segmented, Space, Spin, Splitter, Tooltip } from "antd";
import { useCallback, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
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
import { BlockLinksPanel, DetailsPanel, OutlinePanel } from "./DraftPanels";
import { PanelSlot } from "./panelSlots";
import { ReferencePickerModal, type PickedTarget } from "./ReferencePickerModal";
import { ArchivedLine } from "./ArchiveControls";
import { RestrictionLine } from "./RestrictionBanner";
import { RevisionHistory } from "./RevisionHistory";
import { RichNoteEditor, type RichNoteEditorHandle } from "./RichNoteEditor";
import { SourcesPanel } from "./SourcesPanel";
import { AuthoritiesPanel } from "./toa/AuthoritiesPanel";
import { WordEditor } from "./WordEditor";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useDraftSaving } from "./useDraftSaving";
import { SaveStatus } from "./SaveStatus";

export function DraftEditor({ code, draftId }: { code: string; draftId: number }) {
  const draft = useQuery({
    queryKey: ["draft", code, draftId],
    queryFn: () => draftsApi.get(code, draftId),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });

  if (draft.isPending) {
    return (
      <div style={{ padding: 48, textAlign: "center" }}>
        <Spin />
      </div>
    );
  }
  if (draft.isError) {
    const notFound = draft.error instanceof ApiError && draft.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? "Note not found" : "Could not open this note"}
        subTitle={notFound ? `There is no note ${draftId} in ${code}.` : draft.error.message}
      />
    );
  }
  const reload = () => void draft.refetch();
  const key = `${draft.data.id}:${draft.dataUpdatedAt}`;
  if (draft.data.format === "docx") return <WordEditor key={key} code={code} initial={draft.data} onReload={reload} />;
  return <LoadedEditor key={key} code={code} initial={draft.data} onReload={reload} />;
}

function LoadedEditor({ code, initial, onReload }: { code: string; initial: DraftDetail; onReload: () => void }) {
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
  const [view, setView] = useState<"split" | "edit" | "preview">("split");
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

  return (
    <div className="draft-editor" data-draft={id}>
      <Toolbar>
        <RecordLinks code={code} source={`draft:${id}`} />
        <Input
          aria-label="Note title"
          value={title}
          maxLength={300}
          disabled={readOnly || !!recovery}
          variant="borderless"
          className="u4-title"
          onChange={(e) => {
            setTitle(e.target.value);
            titleRef.current = e.target.value;
            schedule();
          }}
        />
        <SaveStatus state={state} />
        {state.kind === "failed" && (
          <Button size="small" onClick={() => void saving.save()}>
            Retry save
          </Button>
        )}
        <Segmented
          size="small"
          aria-label="Editor mode"
          value={mode}
          onChange={(v) => setMode(v as "rich" | "markdown")}
          options={[
            { label: "Rich", value: "rich" },
            { label: "Markdown", value: "markdown" },
          ]}
        />
        {mode === "markdown" && (
          <Segmented
            size="small"
            aria-label="Layout"
            value={view}
            onChange={(v) => setView(v as typeof view)}
            options={[
              { label: "Edit", value: "edit" },
              { label: "Split", value: "split" },
              { label: "Preview", value: "preview" },
            ]}
          />
        )}
      </Toolbar>

      <RestrictionLine draft={initial} />
      <ArchivedLine code={code} draft={initial} />

      {recovery && (
        <Alert
          type="warning"
          showIcon
          banner
          className="u4-alert"
          title={`Unsaved text from ${formatDateTime(recovery.at)} was kept in this browser.`}
          description={
            recovery.base !== initial.revision.number
              ? `It was written on revision ${recovery.base}; the note is now at revision ${initial.revision.number}. Restoring saves it as a separate revision for you to compare.`
              : "It was never acknowledged by the server."
          }
          action={
            <Space wrap>
              <Button size="small" type="primary" onClick={restoreLocal}>
                Restore it
              </Button>
              <Button size="small" danger onClick={discardLocal}>
                Discard
              </Button>
            </Space>
          }
        />
      )}

      {state.kind === "conflict" && (
        <Alert
          type="error"
          showIcon
          banner
          className="u4-alert"
          title="This note was changed elsewhere."
          description={`Your text was kept on the server as revision ${state.conflict.saved_revision}; the current version is revision ${state.conflict.head_revision}. Nothing has been discarded. Choose how to continue:`}
          action={
            <Space orientation="vertical">
              <Button size="small" type="primary" onClick={() => void copyRevision(state.conflict.saved_revision, "conflict")}>
                Keep mine as a copy
              </Button>
              <Button size="small" onClick={() => void loadLatest()}>
                Load latest
              </Button>
              <Button size="small" onClick={() => makeMineLatest(state.conflict.head_revision)}>
                Make mine the latest
              </Button>
            </Space>
          }
        />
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
            onCreateBlockLink={handleCreateBlockLink}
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

      <PanelSlot name="sources">
        <>
          <SourcesPanel code={code} links={links} />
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
          <BlockLinksPanel
            links={blockLinksQ.data ?? []}
            readOnly={readOnly}
            onAdd={() => setBlockLinkModalOpen(true)}
            onDelete={(linkId) => removeBlockLink.mutate(linkId)}
          />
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
                  <Button size="small" icon={<FileWordOutlined />} onClick={() => void wordCopy()} disabled={!saved}>
                    Convert to Word copy
                  </Button>
                </Tooltip>
                <Button
                  size="small"
                  icon={<DownloadOutlined />}
                  href={draftsApi.downloadUrl(code, id, saving.base)}
                  aria-label="Download the saved revision as Markdown"
                >
                  Download .md
                </Button>
                <Button
                  size="small"
                  icon={<FilePdfOutlined />}
                  href={draftsApi.exportPdfUrl(code, id)}
                  aria-label="Export the current revision as PDF"
                >
                  Export PDF
                </Button>
              </>
            )
          }
        />
      </PanelSlot>
      <PanelSlot name="outline">
        <OutlinePanel text={preview} onJump={jumpTo} />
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
