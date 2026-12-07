import {
  ClearOutlined,
  DownloadOutlined,
  FilePdfOutlined,
  SaveOutlined,
  ShareAltOutlined,
} from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import {
  Alert,
  App,
  Button,
  Checkbox,
  Input,
  Modal,
  Radio,
  Segmented,
  Space,
  Spin,
  Tooltip,
  Typography,
} from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { SuperDoc as SuperDocType } from "superdoc";
import { ApiError } from "@caseorg/api-client/api";
import { Prop, Toolbar } from "@caseorg/ui/shell/parts";
import {
  clearLocalDocx,
  draftsApi,
  newKey,
  readLocalDocx,
  saveDocx,
  writeLocalDocx,
  type ConflictBody,
  type DraftDetail,
  type LocalDocx,
  type SourceLink,
} from "./draftsApi";
import { DetailsPanel } from "./DraftPanels";
import { PanelSlot } from "./panelSlots";
import { AuthoritiesPanel } from "./toa/AuthoritiesPanel";
import { ArchivedLine } from "./ArchiveControls";
import { BlockedList, RestrictionLine } from "./RestrictionBanner";
import { RevisionHistory } from "./RevisionHistory";
import { SourcesPanel } from "./SourcesPanel";
import { formatDate, formatDateTime, formatTime } from "@caseorg/ui/time/zoneTime";

const AUTOSAVE_MS = 4000;
const RETRY_MS = 8000;
type Mode = "editing" | "suggesting" | "viewing";

type SaveState =
  | { kind: "clean"; rev: number; at: string }
  | { kind: "dirty" }
  | { kind: "saving" }
  | { kind: "saved"; rev: number; at: string }
  | { kind: "failed"; message: string }
  | { kind: "conflict"; conflict: ConflictBody };

/**
 * Word draft editor (SuperDoc). The exact DOCX bytes are exported in the browser with tracked
 * changes and comments preserved (never accepted), sent with the expected parent revision and an
 * idempotency key, and shown as "saved" only after the server acknowledges the new revision.
 * Unacknowledged exports are kept in IndexedDB; a stale save becomes a kept conflict branch.
 * SuperDoc telemetry is disabled.
 */
export function WordEditor({ code, initial, onReload }: { code: string; initial: DraftDetail; onReload: () => void }) {
  const id = initial.id;
  const { message, modal } = App.useApp();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const host = useRef<HTMLDivElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);
  const sd = useRef<SuperDocType | null>(null);
  const ready = useRef(false);
  const baseRef = useRef(initial.revision.number);
  const titleRef = useRef(initial.title);
  const ackTitle = useRef(initial.title);
  const changeSeq = useRef(0); // bumps on every document edit after load
  const savedSeq = useRef(0);
  const inflight = useRef(false);
  const pendingKey = useRef<{ seq: number; title: string; key: string } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const lastAt = useRef(initial.revision.created_at);
  const stateRef = useRef<SaveState>({ kind: "clean", rev: initial.revision.number, at: initial.revision.created_at });

  const [state, setStateRaw] = useState<SaveState>(stateRef.current);
  const [title, setTitle] = useState(initial.title);
  const [links, setLinks] = useState<SourceLink[]>(initial.links);
  const [detail, setDetail] = useState<DraftDetail>(initial);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<Mode>(initial.read_only ? "viewing" : "editing");
  const [recovery, setRecovery] = useState<LocalDocx | null>(null);
  const [cleanOpen, setCleanOpen] = useState(false);
  const [freezing, setFreezing] = useState(false);

  const setState = useCallback((s: SaveState) => {
    stateRef.current = s;
    setStateRaw(s);
  }, []);
  const isDirty = () => changeSeq.current !== savedSeq.current || titleRef.current !== ackTitle.current;

  // ---- mount SuperDoc with given bytes

  const mount = useCallback(
    async (blob: Blob) => {
      setLoading(true);
      setLoadError(null);
      ready.current = false;
      sd.current?.destroy();
      sd.current = null;
      try {
        const [{ SuperDoc }] = await Promise.all([import("superdoc"), import("superdoc/style.css")]);
        if (!host.current || !toolbar.current) return;
        host.current.innerHTML = "";
        toolbar.current.innerHTML = "";
        const file = new File([blob], `${initial.title || "draft"}.docx`, {
          type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        });
        sd.current = new SuperDoc({
          selector: host.current,
          document: file,
          documentMode: initial.read_only ? "viewing" : mode,
          role: initial.read_only ? "viewer" : "editor",
          user: { name: "You", email: null },
          telemetry: { enabled: false },
          ui: { toolbar: { container: toolbar.current } },
          onReady: () => {
            ready.current = true;
            setLoading(false);
          },
          onEditorUpdate: () => markChanged(),
          onCommentsUpdate: () => markChanged(),
          onTrackedChangesBulkDecision: () => markChanged(),
          onContentError: () => setLoadError("Word could not display part of this document."),
        });
      } catch (e) {
        setLoadError((e as Error).message);
        setLoading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [initial.title, initial.read_only],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!initial.file_url) {
        setLoading(false);
        return; // restricted: the server withholds the bytes; masked text is shown instead
      }
      try {
        const res = await fetch(initial.file_url, { credentials: "same-origin" });
        if (!res.ok) throw new ApiError(res.status, `Could not load the Word file (${res.status})`);
        const blob = await res.blob();
        if (cancelled) return;
        await mount(blob);
        const local = await readLocalDocx(code, id);
        if (!cancelled && local) setRecovery(local);
      } catch (e) {
        if (!cancelled) {
          setLoadError((e as Error).message);
          setLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
      window.clearTimeout(timer.current);
      sd.current?.destroy();
      sd.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- change tracking and saving

  function markChanged() {
    if (!ready.current || initial.read_only) return;
    changeSeq.current += 1;
    schedule();
  }

  const save = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (inflight.current || stateRef.current.kind === "conflict" || !sd.current) return;
    if (!isDirty()) return;
    inflight.current = true;
    setState({ kind: "saving" });
    const seq = changeSeq.current;
    const ttl = titleRef.current;
    try {
      // Review-preserving export: tracked changes and comments stay in the file, never accepted.
      const blob = await sd.current.export({
        exportType: ["docx"],
        commentsType: "external",
        isFinalDoc: false,
        triggerDownload: false,
        policies: { trackedChanges: "review-preserving", comments: "preserve" },
      });
      await writeLocalDocx(code, id, { blob, title: ttl, base: baseRef.current, at: Date.now() });
      const same = pendingKey.current && pendingKey.current.seq === seq && pendingKey.current.title === ttl;
      const key = same ? pendingKey.current!.key : newKey();
      pendingKey.current = { seq, title: ttl, key };
      const outcome = await saveDocx(code, id, {
        file: blob,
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
      savedSeq.current = seq;
      ackTitle.current = ttl;
      lastAt.current = saved.revision.created_at;
      setLinks(saved.links);
      setDetail(saved);
      setState({ kind: "saved", rev: saved.revision.number, at: saved.revision.created_at });
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
      if (isDirty()) timer.current = window.setTimeout(save, AUTOSAVE_MS);
      else await clearLocalDocx(code, id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setState({ kind: "failed", message: msg });
      const status = err instanceof ApiError ? err.status : 0;
      if (status === 0 || status >= 500) timer.current = window.setTimeout(save, RETRY_MS);
    } finally {
      inflight.current = false;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, id, queryClient, setState]);

  const schedule = useCallback(() => {
    if (stateRef.current.kind === "conflict") return;
    if (!isDirty()) return;
    if (stateRef.current.kind !== "saving" && stateRef.current.kind !== "failed") setState({ kind: "dirty" });
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(save, AUTOSAVE_MS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [save, setState]);

  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isDirty()) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- mode, recovery, conflicts, derivatives

  function changeMode(m: Mode) {
    setMode(m);
    sd.current?.setDocumentMode(m);
  }

  async function restoreLocal() {
    if (!recovery) return;
    baseRef.current = recovery.base; // a stale base becomes a kept conflict branch, never an overwrite
    titleRef.current = recovery.title;
    setTitle(recovery.title);
    const blob = recovery.blob;
    setRecovery(null);
    await mount(blob);
    changeSeq.current += 1;
    schedule();
  }

  async function discardLocal() {
    await clearLocalDocx(code, id);
    setRecovery(null);
  }

  async function reopenRevision(n: number) {
    try {
      const res = await fetch(`/api/proceedings/${code}/drafts/${id}/revisions/${n}/file`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`Could not load revision ${n}`);
      await mount(await res.blob());
      changeSeq.current += 1;
      schedule();
      message.info(`Revision ${n} is in the editor; it saves as a new revision.`);
    } catch (e) {
      message.error((e as Error).message);
    }
  }

  async function keepMineAsCopy(revisionNumber: number) {
    try {
      const copy = await draftsApi.copyRevision(code, id, revisionNumber);
      await clearLocalDocx(code, id);
      savedSeq.current = changeSeq.current;
      ackTitle.current = titleRef.current;
      queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      message.success(`Saved as a separate draft: ${copy.title}`);
      navigate(`/c/${code}/drafts/${copy.id}`);
    } catch (err) {
      message.error(`Could not create the copy: ${err instanceof Error ? err.message : err}`);
    }
  }

  function makeMineLatest(head: number) {
    baseRef.current = head;
    pendingKey.current = null;
    setState({ kind: "dirty" });
    void save();
  }

  async function loadLatest() {
    savedSeq.current = changeSeq.current;
    ackTitle.current = titleRef.current;
    await clearLocalDocx(code, id);
    onReload();
  }

  async function freeze() {
    setFreezing(true);
    try {
      const r = await draftsApi.freezePdf(code, id, baseRef.current);
      setDetail((d) => ({ ...d, revision: { ...d.revision, frozen_pdf: r.frozen_pdf } }));
      message.success(`Frozen PDF of revision ${r.number}: ${r.frozen_pdf?.page_count} page(s)`);
    } catch (e) {
      message.error(`Could not freeze a PDF: ${(e as Error).message}`);
    } finally {
      setFreezing(false);
    }
  }

  const rev = detail.revision.number;
  const frozen = detail.revision.number === baseRef.current ? detail.revision.frozen_pdf : null;
  const shared = detail.uses.export_shared;
  const privateUse = detail.uses.export_private;
  const unsaved = state.kind !== "clean" && state.kind !== "saved";

  const editorPane = (
    <div className="word-pane">
      {loadError && <Alert type="warning" showIcon banner className="u4-alert" title={loadError} />}
      {initial.read_only ? (
        <pre className="word-masked" aria-label="Draft text (passages withheld)">
          {initial.content}
        </pre>
      ) : (
        <>
          <div ref={toolbar} className="word-toolbar" />
          {loading && (
            <div style={{ padding: 48, textAlign: "center" }}>
              <Spin />
            </div>
          )}
          <div ref={host} className="word-host" aria-label={`Word editor: ${title}`} />
        </>
      )}
    </div>
  );

  const review = detail.review;
  const tracked = review ? review.tracked_insertions + review.tracked_deletions : 0;

  const actions = initial.read_only ? (
    <span className="muted">Read-only while a source is not permitted here.</span>
  ) : (
    <>
      <Tooltip title={unsaved ? "Save first: a PDF is frozen from a saved revision" : "Render this exact saved revision to PDF"}>
        <Button size="small" icon={<FilePdfOutlined />} onClick={() => void freeze()} loading={freezing} disabled={unsaved || !!frozen}>
          {frozen ? `PDF frozen (${frozen.page_count} p.)` : "Freeze PDF"}
        </Button>
      </Tooltip>
      <Button size="small" icon={<ClearOutlined />} onClick={() => setCleanOpen(true)} disabled={unsaved}>
        Clean copy…
      </Button>
      <Button
        size="small"
        icon={<DownloadOutlined />}
        href={draftsApi.downloadUrl(code, id, rev)}
        disabled={privateUse ? !privateUse.allowed : false}
      >
        Download .docx
      </Button>
      {shared?.allowed ? (
        <Button size="small" icon={<ShareAltOutlined />} href={draftsApi.downloadUrl(code, id, rev, "export_shared")}>
          .docx for sharing
        </Button>
      ) : (
        <Tooltip title={shared ? <BlockedList decision={shared} /> : null}>
          <Button size="small" icon={<ShareAltOutlined />} disabled>
            Not cleared for sharing
          </Button>
        </Tooltip>
      )}
      {frozen && (
        <Button size="small" icon={<FilePdfOutlined />} href={draftsApi.pdfUrl(code, id, rev)}>
          Frozen PDF (rev {rev})
        </Button>
      )}
    </>
  );

  return (
    <div className="draft-editor" data-draft={id}>
      <Toolbar>
        <Input
          aria-label="Draft title"
          value={title}
          maxLength={300}
          disabled={initial.read_only}
          variant="borderless"
          className="u4-title"
          onChange={(e) => {
            setTitle(e.target.value);
            titleRef.current = e.target.value;
            schedule();
          }}
        />
        <span className="muted">Word</span>
        <SaveStatus state={state} />
        {state.kind === "failed" && (
          <Button size="small" onClick={() => void save()}>
            Retry save
          </Button>
        )}
        {!initial.read_only && (
          <>
            <Segmented
              size="small"
              aria-label="Editing mode"
              value={mode}
              onChange={(v) => changeMode(v as Mode)}
              options={[
                { label: "Editing", value: "editing" },
                { label: "Suggesting", value: "suggesting" },
                { label: "Viewing", value: "viewing" },
              ]}
            />
            <Button size="small" icon={<SaveOutlined />} onClick={() => void save()} disabled={!unsaved || state.kind === "saving"}>
              Save
            </Button>
          </>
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
          title={`An unsaved Word export from ${formatDateTime(recovery.at)} was kept in this browser.`}
          description={
            recovery.base !== initial.revision.number
              ? `It was edited from revision ${recovery.base}; the draft is now at revision ${initial.revision.number}. Restoring saves it as a separate revision for you to compare.`
              : "It was never acknowledged by the server."
          }
          action={
            <Space wrap>
              <Button size="small" type="primary" onClick={() => void restoreLocal()}>
                Restore it
              </Button>
              <Button size="small" danger onClick={() => void discardLocal()}>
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
          title="This draft was changed elsewhere."
          description={`Your document was kept on the server as revision ${state.conflict.saved_revision}; the current version is revision ${state.conflict.head_revision}. Nothing has been discarded.`}
          action={
            <Space orientation="vertical">
              <Button size="small" type="primary" onClick={() => void keepMineAsCopy(state.conflict.saved_revision)}>
                Keep mine as a copy
              </Button>
              <Button
                size="small"
                onClick={() =>
                  modal.confirm({
                    title: "Load the latest revision?",
                    content: `Your version stays on the server as revision ${state.conflict.saved_revision}.`,
                    onOk: () => void loadLatest(),
                  })
                }
              >
                Load latest
              </Button>
              <Button size="small" onClick={() => makeMineLatest(state.conflict.head_revision)}>
                Make mine the latest
              </Button>
            </Space>
          }
        />
      )}

      <div className="draft-body">{editorPane}</div>

      <PanelSlot name="sources">
        <SourcesPanel code={code} links={links} />
        <AuthoritiesPanel
          code={code}
          draftId={id}
          revision={baseRef.current}
          format="docx"
          insertBlocked="Word drafts: copy the table instead"
          onInserted={onReload}
          onReload={onReload}
        />
      </PanelSlot>
      <PanelSlot name="history">
        <RevisionHistory
          code={code}
          draftId={id}
          format="docx"
          onReopen={(_text, n) => void reopenRevision(n)}
          onCopy={(n) => void keepMineAsCopy(n)}
        />
      </PanelSlot>
      <PanelSlot name="details">
        <DetailsPanel
          code={code}
          draft={detail}
          revision={rev}
          links={links}
          onChanged={onReload}
          actions={actions}
          extra={
            <>
              {review && (tracked > 0 || review.comments > 0) && (
                <Prop label="Review">
                  <span className="num">
                    {tracked} tracked change{tracked === 1 ? "" : "s"}, {review.comments} comment
                    {review.comments === 1 ? "" : "s"}
                  </span>
                  <div className="muted">Kept in revision {rev}; never accepted automatically.</div>
                </Prop>
              )}
              {detail.derivation && detail.derivation.tracked_changes === "accepted" && (
                <Prop label="Clean copy">
                  Of revision <span className="num">{String(detail.derivation.source_revision)}</span>: tracked changes
                  accepted, comments {String(detail.derivation.comments)} (chosen by {String(detail.derivation.chosen_by)}).
                </Prop>
              )}
              {frozen && (
                <Prop label="Frozen PDF">
                  <span className="num">
                    Rev {rev} · {frozen.page_count} p.
                  </span>
                  <div className="mono muted u4-hash" title={frozen.sha256}>
                    {frozen.sha256}
                  </div>
                </Prop>
              )}
            </>
          }
        />
      </PanelSlot>

      <CleanCopyModal
        open={cleanOpen}
        revision={rev}
        onClose={() => setCleanOpen(false)}
        onCreate={async (comments) => {
          const copy = await draftsApi.cleanCopy(code, id, rev, comments);
          queryClient.invalidateQueries({ queryKey: ["drafts", code] });
          message.success(`Clean copy created: ${copy.title}`);
          navigate(`/c/${code}/drafts/${copy.id}`);
        }}
      />
    </div>
  );
}

function CleanCopyModal({
  open,
  revision,
  onClose,
  onCreate,
}: {
  open: boolean;
  revision: number;
  onClose: () => void;
  onCreate: (comments: "keep" | "remove") => Promise<void>;
}) {
  const [comments, setComments] = useState<"keep" | "remove">("keep");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Modal
      title={`Clean copy of revision ${revision}`}
      open={open}
      onCancel={onClose}
      okText="Create clean copy"
      okButtonProps={{ disabled: !confirm, loading: busy }}
      onOk={async () => {
        setBusy(true);
        setError(null);
        try {
          await onCreate(comments);
          onClose();
        } catch (e) {
          setError((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
      destroyOnHidden
    >
      <Typography.Paragraph>
        A clean copy is a <strong>new, separate draft</strong> in which every tracked change is accepted. This draft and
        its revisions keep their tracked changes and comments. Your choice is recorded on the copy.
      </Typography.Paragraph>
      <Radio.Group value={comments} onChange={(e) => setComments(e.target.value)} style={{ marginBottom: 12 }}>
        <Space orientation="vertical">
          <Radio value="keep">Keep comments</Radio>
          <Radio value="remove">Remove comments</Radio>
        </Space>
      </Radio.Group>
      <Checkbox checked={confirm} onChange={(e) => setConfirm(e.target.checked)}>
        Accept all tracked changes in the copy
      </Checkbox>
      {error && <Alert type="error" title={error} style={{ marginTop: 12 }} />}
    </Modal>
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
      text = "Save failed — your changes are kept";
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
