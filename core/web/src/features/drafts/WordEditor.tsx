import { RecordLinks } from "../links/RecordLinks";
import { ClearOutlined, DownloadOutlined, EditOutlined, FilePdfOutlined, FileWordOutlined, SaveOutlined } from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Spin } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import type { SuperDoc as SuperDocType } from "superdoc";
import { ApiError, apiUrl } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu, type PickOption } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import {
  clearLocalDocx,
  draftsApi,
  linkedPictureWords,
  newKey,
  readLocalDocx,
  saveDocx,
  writeLocalDocx,
  type DraftDetail,
  type LocalDocx,
  type SourceLink,
} from "./draftsApi";
import { CleanCopyModal } from "./CleanCopyModal";
import { ConflictAlert, RecoveryAlert, WordFileAlerts } from "./DraftAlerts";
import { saveFile } from "../downloads/saveFile";
import { DetailsPanel } from "./DraftPanels";
import { DraftNotice } from "./draftNotice";
import { DraftTitle } from "./DraftTitle";
import { PanelSlot } from "./panelSlots";
import { AuthoritiesPanel } from "./toa/AuthoritiesPanel";
import { ArchivedLine } from "./ArchiveControls";
import { RestrictionLine } from "./RestrictionBanner";
import { RevisionHistory } from "./RevisionHistory";
import { useBeforeCopy } from "./cite/BeforeCopy";
import { CitationLine } from "./cite/CitationLine";
import { CitationSources } from "./cite/CitationSources";
import { useShowInWord } from "./cite/useShowInWord";
import { useCitationFixes } from "./cite/useCitationFixes";
import { useCitations } from "./cite/useCitations";
import { useDraftSaving } from "./useDraftSaving";
import { SaveStatus } from "./SaveStatus";
import { isDesktopApp } from "../settings/desktopBridge";
import { WordDraftActions, WordDraftProps } from "./WordDraftDetails";

type Mode = "editing" | "suggesting" | "viewing";

const MODES: PickOption<Mode>[] = [
  { label: "Editing", value: "editing" },
  { label: "Suggesting", value: "suggesting" },
  { label: "Viewing", value: "viewing" },
];

/**
 * Word draft editor (SuperDoc). The exact DOCX bytes are exported in the browser with tracked
 * changes and comments preserved (never accepted), sent with the expected parent revision and an
 * idempotency key, and shown as "saved" only after the server acknowledges the new revision.
 * Unacknowledged exports are kept in IndexedDB; a stale save becomes a kept conflict branch.
 * SuperDoc telemetry is disabled.
 */
export function WordEditor({ code, initial, onReload, onOpenWord }: {
  code: string;
  initial: DraftDetail;
  onReload: () => void;
  onOpenWord: (id: number) => Promise<void>;
}) {
  const id = initial.id;
  const { message } = App.useApp();
  const navigate = useNavigate();
  const desktop = isDesktopApp();
  const { key: locationKey } = useLocation();
  const [params] = useSearchParams();
  const requestedEditing = params.get("word") === "edit" && !initial.read_only;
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
  const [loading, setLoading] = useState(requestedEditing);
  const [mode, setMode] = useState<Mode | null>(requestedEditing ? "editing" : null);
  const modeRef = useRef(mode);
  const browserOpen = mode !== null;
  const [openingExternal, setOpeningExternal] = useState(false);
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

  const showInDraft = useShowInWord(sd, () => browserOpen, () => changeMode("viewing"));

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
        const file = new File([blob], `${titleRef.current || "draft"}.docx`, {
          type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        });
        sd.current = new SuperDoc({
          selector: host.current,
          document: file,
          documentMode: modeRef.current ?? "viewing",
          role: initial.read_only ? "viewer" : "editor",
          user: { name: "You", email: null },
          telemetry: { enabled: false },
          // Comments and tracked-change cards: beside the page when there is room, otherwise inline under the text
          // (the editor pane is often narrower than a page plus the sidebar).
          ui: { toolbar: { container: toolbar.current }, comments: { layout: "auto" } },
          onReady: () => {
            ready.current = true;
            setLoading(false);
            showInDraft.opened();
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
    [initial.read_only],
  );

  useEffect(() => {
    if (!browserOpen) return;
    let cancelled = false;
    (async () => {
      try {
        // External saves can advance the head without remounting an active browser editor.
        const latest = await draftsApi.get(code, id);
        if (cancelled) return;
        titleRef.current = latest.title;
        setTitle(latest.title);
        setLinks(latest.links);
        setDetail(latest);
        saving.reset(latest.revision);
        if (latest.read_only || !latest.file_url) {
          setLoading(false);
          return;
        }
        const res = await fetch(latest.file_url, { credentials: "same-origin" });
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
  }, [browserOpen]);

  useEffect(() => {
    if (requestedEditing && modeRef.current !== "editing") changeMode("editing");
  }, [locationKey, requestedEditing]);

  // ---- change tracking and saving

  function markChanged() {
    if (!ready.current || initial.read_only || modeRef.current === "viewing") return;
    changeSeq.current += 1;
    saving.changed();
  }

  // ---- mode, recovery, conflicts, derivatives

  function changeMode(m: Mode) {
    if (!modeRef.current) setLoading(true);
    modeRef.current = m;
    setMode(m);
    sd.current?.setDocumentMode(m);
  }

  async function openExternal() {
    setOpeningExternal(true);
    try {
      await onOpenWord(id);
    } finally {
      setOpeningExternal(false);
    }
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

  /** A fix was saved as a tracked change: show that revision, also in the open editor. */
  async function showFixed(latest: DraftDetail) {
    if (!saving.active) return;
    if (saving.busy()) {
      message.warning("You typed while the change was saved. Look at both under History.");
      return;
    }
    saving.reset(latest.revision);
    setDetail(latest);
    setLinks(latest.links);
    void queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
    void queryClient.invalidateQueries({ queryKey: ["drafts", code] });
    if (!modeRef.current || !latest.file_url) return;
    try {
      const res = await fetch(latest.file_url, { credentials: "same-origin" });
      if (!res.ok) throw new ApiError(res.status, `Could not load the Word file (${res.status})`);
      const blob = await res.blob();
      if (saving.active) await mount(blob);
    } catch (e) {
      setLoadError((e as Error).message);
    }
  }

  async function freeze() {
    setFreezing(true);
    try {
      const r = await draftsApi.freezePdf(code, id, saving.base);
      setDetail((d) => ({ ...d, revision: { ...d.revision, frozen_pdf: r.frozen_pdf } }));
      message.success(`Frozen PDF of revision ${r.number}: ${r.frozen_pdf?.page_count} page(s)`);
      if (r.linked_pictures) message.warning(linkedPictureWords(r.linked_pictures));
    } catch (e) {
      message.error(`Could not freeze a PDF: ${(e as Error).message}`);
    } finally {
      setFreezing(false);
    }
  }

  const rev = detail.revision.number;
  const frozen = detail.revision.number === saving.base ? detail.revision.frozen_pdf : null;
  const privateUse = detail.uses.export_private;
  const unsaved = state.kind !== "clean" && state.kind !== "saved";

  const citations = useCitations(code, id, saving.base, { unsaved, followList: true });
  const fixes = useCitationFixes(code, id, citations, { word: true, unsaved: unsaved || !!recovery || loading, onFixed: showFixed });

  const editorPane = (
    <div className="word-pane">
      {loadError && <Alert type="warning" showIcon banner className="u4-alert" title={loadError} />}
      {!detail.read_only && <WordFileAlerts review={detail.review} editing={browserOpen && mode !== "viewing"} />}
      {detail.read_only ? (
        <pre className="word-masked" aria-label="Draft text (passages withheld)">
          {detail.content}
        </pre>
      ) : browserOpen ? (
        <>
          <div ref={toolbar} className="word-toolbar" />
          {loading && (
            <div className="u4-loading"><Spin /></div>
          )}
          <div ref={host} className="word-host" aria-label={`Word editor: ${title}`} />
        </>
      ) : (
        <EmptyState icon={<FileWordOutlined />} title={desktop ? "Edit this draft in Word" : "Edit this draft in Word or here"}
          actions={<Button onClick={() => changeMode("viewing")}>Quick view</Button>}>
          {desktop
            ? "Save in Word and your changes come back here."
            : "A downloaded file stays on your computer. To save changes here, choose Edit in browser."}
        </EmptyState>
      )}
    </div>
  );

  const copies = useBeforeCopy(citations, rev);
  const file = {
    frozen, freezing, unsaved,
    onFreeze: () => copies.before({ title: "Freeze PDF", go: "Freeze anyway", make: () => void freeze() }),
    onClean: () => setCleanOpen(true),
    onDownload: (title: string, href: string) => copies.before({ title, go: "Download anyway", make: () => saveFile(href) }),
  };
  const downloadUrl = draftsApi.downloadUrl(code, id, rev);

  return (
    <div className="draft-editor word-draft-editor" data-draft={id}>
      <PageHeader
        title={
          <DraftTitle
            label="Draft title"
            value={title}
            readOnly={detail.read_only || !browserOpen || mode === "viewing"}
            disabled={loading || !!loadError || !!recovery}
            onChange={(next) => {
              setTitle(next);
              titleRef.current = next;
              saving.changed();
            }}
          />
        }
        name={title}
        sub={<span className="u4-head-sub"><SaveStatus state={state} /><RecordLinks code={code} source={`draft:${id}`} /></span>}
        actions={<>
          {state.kind === "failed" && <Button onClick={() => void saving.save()}>Retry save</Button>}
          {!detail.read_only && browserOpen && (
            <>
              <PickMenu label="Mode" value={mode ?? "viewing"} onChange={changeMode} options={MODES} />
              <Button aria-label="Save" icon={<SaveOutlined />} onClick={() => void saving.save()} disabled={!unsaved || state.kind === "saving" || state.kind === "conflict"}>
                Save
              </Button>
            </>
          )}
          {!detail.read_only && !browserOpen && <Button icon={<EditOutlined />} onClick={() => changeMode("editing")}>Edit in browser</Button>}
          {!detail.read_only && (
            <Button
              type="primary"
              icon={desktop ? <FileWordOutlined /> : <DownloadOutlined />}
              href={desktop ? undefined : downloadUrl}
              download={!desktop}
              onClick={desktop ? () => void openExternal() : undefined}
              loading={openingExternal}
              disabled={unsaved || !!recovery || privateUse?.allowed === false}
            >
              {desktop ? "Open in Word" : "Download .docx to edit"}
            </Button>
          )}
          {!detail.read_only && (
            <MoreMenu
              label={`More actions for ${title || "this draft"}`}
              items={[
                {
                  key: "freeze", label: frozen ? `PDF frozen (${frozen.page_count} p.)` : "Freeze PDF", icon: <FilePdfOutlined />,
                  disabled: unsaved || !!frozen || freezing, reason: frozen ? "Under Details" : "Save first: a PDF is frozen from a saved revision",
                  onSelect: file.onFreeze,
                },
                {
                  key: "clean", label: "Clean copy…", icon: <ClearOutlined />, disabled: unsaved,
                  reason: "Save first", onSelect: file.onClean,
                },
              ]}
            />
          )}
        </>}
      />

      <RestrictionLine draft={detail} />
      <ArchivedLine code={code} draft={detail} />
      <DraftNotice code={code} id={detail.id} />

      {recovery && (
        <RecoveryAlert word at={recovery.at} base={recovery.base} current={rev}
          onRestore={() => void restoreLocal()} onDiscard={() => void discardLocal()} />
      )}
      {state.kind === "conflict" && (
        <ConflictAlert
          word
          conflict={state.conflict}
          onKeepCopy={() => void copyRevision(state.conflict.saved_revision, "conflict")}
          onLoadLatest={loadLatest}
          onMakeLatest={() => makeMineLatest(state.conflict.head_revision)}
        />
      )}

      <div className="draft-body" inert={!!recovery}>{editorPane}</div>
      <CitationLine citations={citations} />

      <PanelSlot name="sources">
        <CitationSources code={code} links={links} citations={citations} onShow={detail.read_only ? undefined : showInDraft.show}
          fixes={detail.read_only ? undefined : fixes}>
          <AuthoritiesPanel
            code={code}
            draftId={id}
            revision={saving.base}
            format="docx"
            insertBlocked="Word drafts: copy the table instead"
            onInserted={onReload}
            onReload={onReload}
          />
        </CitationSources>
      </PanelSlot>
      <PanelSlot name="history">
        <RevisionHistory
          code={code}
          draftId={id}
          format="docx"
          canReopen={browserOpen && mode !== "viewing" && !unsaved && !loading && !recovery && !detail.read_only}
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
          actions={<WordDraftActions code={code} draft={detail} {...file} />}
          extra={<WordDraftProps draft={detail} frozen={frozen} />}
        />
      </PanelSlot>

      {copies.dialog}
      <CleanCopyModal
        open={cleanOpen}
        revision={rev}
        facts={copies.list(() => setCleanOpen(false))}
        afterClose={copies.closed}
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
