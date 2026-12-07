import { DownloadOutlined, FilePdfOutlined, FileWordOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Result, Segmented, Space, Spin, Splitter, Tooltip, Typography } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
import {
  clearLocal,
  draftsApi,
  newKey,
  readLocal,
  writeLocal,
  type ConflictBody,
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
import { formatDate, formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";

const AUTOSAVE_MS = 1500;
const RETRY_MS = 5000;

type SaveState =
  | { kind: "clean"; rev: number; at: string }
  | { kind: "dirty" }
  | { kind: "saving" }
  | { kind: "saved"; rev: number; at: string }
  | { kind: "failed"; message: string }
  | { kind: "conflict"; conflict: ConflictBody };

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
  const baseRef = useRef(initial.revision.number); // revision the editor text derives from
  const ackText = useRef(initial.content); // last text the server acknowledged as head
  const ackTitle = useRef(initial.title);
  const inflight = useRef(false);
  const pendingKey = useRef<{ text: string; title: string; key: string } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const lastAt = useRef(initial.revision.created_at); // when the acknowledged revision was saved
  const stateRef = useRef<SaveState>({ kind: "clean", rev: initial.revision.number, at: initial.revision.created_at });

  const [state, setStateRaw] = useState<SaveState>(stateRef.current);
  const [title, setTitle] = useState(initial.title);
  const [preview, setPreview] = useState(initial.content);
  const [links, setLinks] = useState<SourceLink[]>(initial.links);
  const [recovery, setRecovery] = useState<LocalCopy | null>(() => {
    if (initial.read_only) return null;
    const local = readLocal(code, id);
    if (!local) return null;
    if (local.text === initial.content && local.title === initial.title) {
      clearLocal(code, id);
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

  const setState = useCallback((s: SaveState) => {
    stateRef.current = s;
    setStateRaw(s);
  }, []);

  const isDirty = () => textRef.current !== ackText.current || titleRef.current !== ackTitle.current;

  const save = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (inflight.current || stateRef.current.kind === "conflict") return;
    if (!isDirty()) return;
    const text = textRef.current;
    const ttl = titleRef.current;
    // A retry of the same text reuses its key, so a save that did land is not duplicated.
    const same = pendingKey.current && pendingKey.current.text === text && pendingKey.current.title === ttl;
    const key = same ? pendingKey.current!.key : newKey();
    pendingKey.current = { text, title: ttl, key };
    inflight.current = true;
    setState({ kind: "saving" });
    try {
      const outcome = await draftsApi.save(code, id, {
        content: text,
        parent_revision: baseRef.current,
        idempotency_key: key,
        title: ttl,
      });
      pendingKey.current = null;
      if (outcome.kind === "conflict") {
        setState({ kind: "conflict", conflict: outcome.conflict });
        return;
      }
      const saved = outcome.draft;
      baseRef.current = saved.revision.number;
      ackText.current = text;
      ackTitle.current = ttl;
      lastAt.current = saved.revision.created_at;
      setLinks(saved.links);
      setState({ kind: "saved", rev: saved.revision.number, at: saved.revision.created_at });
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
      if (isDirty()) {
        timer.current = window.setTimeout(save, AUTOSAVE_MS); // typed more while saving
      } else {
        clearLocal(code, id);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState({ kind: "failed", message: msg });
      // Network or server trouble: keep the text (it is also in local storage) and retry.
      const status = err instanceof ApiError ? err.status : 0;
      if (status === 0 || status >= 500) timer.current = window.setTimeout(save, RETRY_MS);
    } finally {
      inflight.current = false;
    }
  }, [code, id, queryClient, setState]);

  const schedule = useCallback(() => {
    if (!isDirty() && stateRef.current.kind !== "conflict") {
      // Back to the acknowledged text (e.g. undo, or after loading the latest revision).
      window.clearTimeout(timer.current);
      clearLocal(code, id);
      if (stateRef.current.kind === "dirty") setState({ kind: "clean", rev: baseRef.current, at: lastAt.current });
      return;
    }
    writeLocal(code, id, { text: textRef.current, title: titleRef.current, base: baseRef.current, at: Date.now() });
    if (stateRef.current.kind === "conflict") return;
    if (stateRef.current.kind !== "saving" && stateRef.current.kind !== "failed") setState({ kind: "dirty" });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(save, AUTOSAVE_MS);
  }, [code, id, save, setState]);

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

  // Warn before leaving with unacknowledged text, and save on tab hide.
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isDirty()) e.preventDefault();
    };
    const onHide = () => {
      if (document.visibilityState === "hidden" && isDirty()) void save();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      document.removeEventListener("visibilitychange", onHide);
      window.clearTimeout(timer.current);
      if (isDirty()) void save(); // switching notes: flush (local copy stays until acknowledged)
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [save]);

  // ---- recovery and conflicts

  function restoreLocal() {
    if (!recovery) return;
    baseRef.current = recovery.base; // a stale base becomes a kept conflict branch, never an overwrite
    titleRef.current = recovery.title;
    setTitle(recovery.title);
    setRecovery(null);
    replaceText(recovery.text);
    schedule();
  }

  function discardLocal() {
    clearLocal(code, id);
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
    baseRef.current = latest.revision.number;
    ackText.current = latest.content;
    ackTitle.current = latest.title;
    lastAt.current = latest.revision.created_at;
    titleRef.current = latest.title;
    setTitle(latest.title);
    setLinks(latest.links);
    clearLocal(code, id);
    setState({ kind: "clean", rev: latest.revision.number, at: latest.revision.created_at });
    replaceText(latest.content);
    window.clearTimeout(timer.current);
    queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
  }

  async function keepMineAsCopy(revisionNumber: number) {
    try {
      const copy = await draftsApi.copyRevision(code, id, revisionNumber);
      clearLocal(code, id);
      ackText.current = textRef.current; // the text is safe on the server as that revision and the copy
      ackTitle.current = titleRef.current;
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      message.success(`Saved as a separate note: ${copy.title}`);
      navigate(`/c/${code}/drafts/${copy.id}`);
    } catch (err) {
      message.error(`Could not create the copy: ${err instanceof Error ? err.message : err}`);
    }
  }

  function makeMineLatest(head: number) {
    baseRef.current = head;
    setState({ kind: "dirty" });
    pendingKey.current = null;
    void save();
  }

  // ---- render

  async function wordCopy() {
    try {
      const copy = await draftsApi.convertToWord(code, id, baseRef.current);
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      message.success(`Word copy created: ${copy.title}`);
      navigate(`/c/${code}/drafts/${copy.id}`);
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
        <Input
          aria-label="Note title"
          value={title}
          maxLength={300}
          disabled={readOnly}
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
          <Button size="small" onClick={() => void save()}>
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
              <Button size="small" type="primary" onClick={() => void keepMineAsCopy(state.conflict.saved_revision)}>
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

      <div className="draft-body">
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
            revision={baseRef.current}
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
          onReopen={(text, n) => {
            replaceText(text);
            message.info(`Revision ${n} is in the editor; it saves as a new revision.`);
          }}
          onCopy={(n) => void keepMineAsCopy(n)}
        />
      </PanelSlot>
      <PanelSlot name="details">
        <DetailsPanel
          code={code}
          draft={initial}
          revision={baseRef.current}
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
                  href={draftsApi.downloadUrl(code, id, baseRef.current)}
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

function SaveStatus({ state }: { state: SaveState }) {
  let text: string;
  let type: "secondary" | "success" | "danger" | "warning" | undefined = "secondary";
  switch (state.kind) {
    case "clean":
      text = `Saved (rev ${state.rev}, ${fmtTime(state.at)})`;
      break;
    case "saved":
      text = `Saved (rev ${state.rev}, ${fmtTime(state.at)})`;
      type = "success";
      break;
    case "dirty":
      text = "Unsaved changes…";
      break;
    case "saving":
      text = "Saving…";
      break;
    case "failed":
      text = "Save failed — your text is kept";
      type = "danger";
      break;
    case "conflict":
      text = `Not saved as current — kept as rev ${state.conflict.saved_revision}`;
      type = "warning";
      break;
  }
  return (
    <Typography.Text type={type} role="status" aria-live="polite" className="num" style={{ whiteSpace: "nowrap" }}>
      {text}
      {state.kind === "failed" && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {" "}
          ({state.message})
        </Typography.Text>
      )}
    </Typography.Text>
  );
}

function fmtTime(iso: string): string {
  const sameDay = formatDate(iso) === formatDate(Date.now());
  return sameDay ? formatTime(iso, { seconds: true }) : formatDateTime(iso, { seconds: true });
}
