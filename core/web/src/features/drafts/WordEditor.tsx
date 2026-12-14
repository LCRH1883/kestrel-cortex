import { RecordLinks } from "../links/RecordLinks";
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
import { ApiError, apiUrl } from "@caseorg/api-client/api";
import { Prop, Toolbar } from "@caseorg/ui/shell/parts";
import {
  clearLocalDocx,
  draftsApi,
  newKey,
  readLocalDocx,
  saveDocx,
  writeLocalDocx,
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
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useDraftSaving } from "./useDraftSaving";
import { SaveStatus } from "./SaveStatus";

type Mode = "editing" | "suggesting" | "viewing";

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
  const [owner] = useState(newKey);
  const titleRef = useRef(initial.title);
  const changeSeq = useRef(0); // bumps on every document edit after load
  const [title, setTitle] = useState(initial.title);
  const [links, setLinks] = useState<SourceLink[]>(initial.links);
  const [detail, setDetail] = useState<DraftDetail>(initial);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<Mode>(initial.read_only ? "viewing" : "editing");
  const [recovery, setRecovery] = useState<LocalDocx | null>(null);
  const [cleanOpen, setCleanOpen] = useState(false);
  const [freezing, setFreezing] = useState(false);

  const { state, saving, copyRevision, makeMineLatest } = useDraftSaving<Blob>(code, initial, {
    current: () => ({ value: changeSeq.current, title: titleRef.current }),
    capture: async (edit, base) => {
      if (!sd.current) throw new Error("The Word editor is unavailable");
      const blob = await sd.current.export({
        exportType: ["docx"],
        commentsType: "external",
        isFinalDoc: false,
        triggerDownload: false,
        policies: { trackedChanges: "review-preserving", comments: "preserve" },
      });
      await writeLocalDocx(code, id, { blob, title: edit.title, base, at: Date.now(), owner });
      return blob;
    },
    submit: (file, title, parent_revision, idempotency_key) =>
      saveDocx(code, id, { file, title, parent_revision, idempotency_key }),
    clear: () => clearLocalDocx(code, id, owner),
    onSaved: (saved) => {
      setLinks(saved.links);
      setDetail(saved);
    },
    onClose: (captured) => {
      ready.current = false;
      const editor = sd.current;
      void captured.then(() => {
        editor?.destroy();
        if (sd.current === editor) sd.current = null;
      });
    },
  });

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
        const [blob, local] = await Promise.all([res.blob(), readLocalDocx(code, id)]);
        if (cancelled) return;
        if (local) setRecovery(local);
        await mount(blob);
      } catch (e) {
        if (!cancelled) {
          setLoadError((e as Error).message);
          setLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ---- change tracking and saving

  function markChanged() {
    if (!ready.current || initial.read_only) return;
    changeSeq.current += 1;
    saving.changed();
  }

  // ---- mode, recovery, conflicts, derivatives

  function changeMode(m: Mode) {
    setMode(m);
    sd.current?.setDocumentMode(m);
  }

  async function restoreLocal() {
    if (!recovery) return;
    saving.setBase(recovery.base); // a stale base becomes a kept conflict branch, never an overwrite
    titleRef.current = recovery.title;
    setTitle(recovery.title);
    const blob = recovery.blob;
    setRecovery(null);
    await mount(blob);
    changeSeq.current += 1;
    saving.changed();
  }

  async function discardLocal() {
    await clearLocalDocx(code, id, recovery?.owner);
    setRecovery(null);
  }

  async function reopenRevision(n: number) {
    try {
      const res = await fetch(apiUrl(`proceedings/${code}/drafts/${id}/revisions/${n}/file`), { credentials: "same-origin" });
      if (!res.ok) throw new Error(`Could not load revision ${n}`);
      const blob = await res.blob();
      if (!saving.active || saving.busy()) return;
      await mount(blob);
      changeSeq.current += 1;
      saving.changed();
      message.info(`Revision ${n} is in the editor; it saves as a new revision.`);
    } catch (e) {
      message.error((e as Error).message);
    }
  }

  function loadLatest() {
    if (!saving.unchangedConflict()) {
      message.warning("Your edits have changed since the conflict. Save them before reloading.");
      return;
    }
    saving.reset(detail.revision);
    onReload();
  }

  async function freeze() {
    setFreezing(true);
    try {
      const r = await draftsApi.freezePdf(code, id, saving.base);
      setDetail((d) => ({ ...d, revision: { ...d.revision, frozen_pdf: r.frozen_pdf } }));
      message.success(`Frozen PDF of revision ${r.number}: ${r.frozen_pdf?.page_count} page(s)`);
    } catch (e) {
      message.error(`Could not freeze a PDF: ${(e as Error).message}`);
    } finally {
      setFreezing(false);
    }
  }

  const rev = detail.revision.number;
  const frozen = detail.revision.number === saving.base ? detail.revision.frozen_pdf : null;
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
        <RecordLinks code={code} source={`draft:${id}`} />
        <Input
          aria-label="Draft title"
          value={title}
          maxLength={300}
          disabled={initial.read_only || loading || !!loadError || !!recovery}
          variant="borderless"
          className="u4-title"
          onChange={(e) => {
            setTitle(e.target.value);
            titleRef.current = e.target.value;
            saving.changed();
          }}
        />
        <span className="muted">Word</span>
        <SaveStatus state={state} />
        {state.kind === "failed" && (
          <Button size="small" onClick={() => void saving.save()}>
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
            <Button size="small" icon={<SaveOutlined />} onClick={() => void saving.save()} disabled={!unsaved || state.kind === "saving" || state.kind === "conflict"}>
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
              <Button size="small" type="primary" onClick={() => void copyRevision(state.conflict.saved_revision, "conflict")}>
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

      <div className="draft-body" inert={!!recovery}>{editorPane}</div>

      <PanelSlot name="sources">
        <SourcesPanel code={code} links={links} />
        <AuthoritiesPanel
          code={code}
          draftId={id}
          revision={saving.base}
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
          canReopen={!unsaved && !loading && !recovery && !initial.read_only}
          onReopen={(_text, n) => void reopenRevision(n)}
          onCopy={(n) => void copyRevision(n)}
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
          if (saving.canLeaveAfterCopy()) navigate(`/c/${code}/drafts/${copy.id}`);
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
