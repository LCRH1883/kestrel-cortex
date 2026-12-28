import { CloseOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Drawer, Modal, Space, Spin } from "antd";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { useReadOnly } from "../source/readOnly";
import { usePassageToolBar } from "../source/passageTools";
import { ProcessingState } from "../source/ProcessingState";
import { Document, Page } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";
import { api, fileUrl, type RunSummary } from "@caseorg/api-client/api";
import { CommentComposer } from "./CommentComposer";
import { listSourceComments, type CommentCategory, type SourceComment } from "./comments";
import { useInlineForms } from "./inline";
import { LinkToClaimModal } from "./LinkToClaimModal";
import { PassageActions } from "./PassageActions";
import { PageMarks, usePageMarks } from "./pageMarks";
import { PassagesPanel } from "./PassagesPanel";
import { PdfToolbar, type PdfZoom } from "./PdfToolbar";
import { SelectionToolbar } from "./SelectionToolbar";
import { PassageLegend } from "./passageMarks";
import "./pdf.css";
import { getAnchor, pageTextQuery, sourceUses, type Anchor } from "./types";
import { usePageSelection } from "./usePageSelection";
import { usePassageWork } from "./usePassageWork";
import { PDF_OPTIONS } from "./worker";

export * from "./comments";

/** Width kept free for a vertical scrollbar when fitting the page to the pane (classic scrollbars are ~15px). */
const SCROLLBAR_ALLOWANCE = 16;

export interface PdfReaderProps {
  code: string;
  label: string;
  version: number;
  page: number;
  /** Anchor to highlight and scroll to (from ?anchor=). */
  anchorId?: number;
  readingId?: number;
  readingLine?: number;
  onPageChange: (page: number) => void;
  /** Pre-selected allegation in the Link to claim form. */
  defaultClaim?: string;
  /** Optional pre-fetched comments to render as highlight overlays. */
  comments?: SourceComment[];
  /** Called when a user clicks a comment highlight on the page. */
  onSelectComment?: (comment: SourceComment) => void;
  /** The toolbar's ⋯ menu (e.g. Run OCR), placed last, after Passages. */
  toolbarExtra?: ReactNode;
  /** Opens the screen's "Find in this document", from the toolbar. */
  onFind?: () => void;
  /** Bump to reload the reading copy after it was re-made (e.g. by OCR). */
  rev?: number | string;
  /** A screen-specific action on the selected passage, shown first (e.g. Add as paragraph). */
  selectionAction?: SelectionAction;
  /** Latest extraction run to show processing/error state; pass null when a parent already renders ProcessingState. */
  latestRun?: RunSummary | null;
}

export interface SelectionAction {
  label: string;
  icon?: ReactNode;
  /** Gets the stored text of the selection, its page, where it starts in that page's stored text, and its anchor. */
  onSelect: (sel: { page: number; text: string; start: number; anchorId: number | null }) => void | Promise<void>;
  /** Further uses of the selected text, in a menu beside the action. They get no anchor: nothing is cited. */
  more?: { label: string; items: Array<{ key: string; label: string; onSelect: (text: string) => void | Promise<void> }> };
}

/**
 * Page-addressable PDF reader with app-owned highlights and passage actions.
 * Text selection is aligned to the page's *stored* text (see align.ts); what
 * gets cited is always the server-resolved quote.
 */
export function PdfReader({
  code,
  label,
  version: v,
  page,
  anchorId,
  readingId,
  readingLine,
  onPageChange,
  defaultClaim,
  comments: commentsProp,
  onSelectComment,
  toolbarExtra,
  onFind,
  rev = 0,
  selectionAction,
  latestRun,
}: PdfReaderProps) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  // In a side panel the passage tools dock inside the reader instead of a drawer or modal.
  const docked = useInlineForms();
  const [numPages, setNumPages] = useState<number>();
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [zoom, setZoom] = useState<PdfZoom>("fit");
  const [fitWidth, setFitWidth] = useState(600);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement | null>(null);
  const [rendered, setRendered] = useState(0);
  const [linkOpen, setLinkOpen] = useState(false);
  const [modalAnchor, setModalAnchor] = useState<Anchor | null>(null);
  const [modalError, setModalError] = useState<string | null>(null);
  const inheritedReadOnly = useReadOnly();
  const [commentOpen, setCommentOpen] = useState(false);
  const [commentBody, setCommentBody] = useState("");
  const [commentCategory, setCommentCategory] = useState<CommentCategory>("note");
  const [commentSaving, setCommentSaving] = useState(false);
  const [passagesOpen, setPassagesOpen] = useState(false);
  const passageTools = usePassageToolBar();

  const file = useMemo(() => fileUrl(code, label, v, "reading") + (rev ? `&rev=${rev}` : "")
    + (readingId ? `&reading=${readingId}` : anchorId ? `&anchor=${anchorId}` : ""), [code, label, v, rev, anchorId, readingId]);
  const text = useQuery(pageTextQuery(code, label, v, page, anchorId, readingId));
  const runId = text.isSuccess ? text.data.run?.id : undefined;
  const readOnly = inheritedReadOnly || !!readingId || !!text.data?.historical || (!!anchorId && !text.isSuccess);
  const block = text.isSuccess ? text.data.blocks[0] : undefined;
  const focus = useQuery({
    queryKey: ["anchor", code, anchorId],
    queryFn: () => getAnchor(code, anchorId!),
    enabled: !!anchorId,
  });
  const uses = useQuery({ queryKey: ["uses", code, label, v], queryFn: () => sourceUses(code, label, v) });
  const commentsQuery = useQuery({
    queryKey: ["comments", code, label, v],
    queryFn: () => listSourceComments(code, label, v),
    enabled: commentsProp === undefined,
  });
  const commentsList = commentsProp ?? commentsQuery.data ?? [];

  const { pending, selBox, alignError, clearSelection, choose } = usePageSelection({
    page, runId, block, pageRef, scrollRef, resetOn: `${label}:${v}:${anchorId}`,
  });
  const { ensureAnchor, busy, setBusy, toTask, toNote, copyCitation } = usePassageWork({
    code, label, version: v, runId, readOnly, pending, clearSelection,
  });

  // Fit-to-width follows the pane size. It is measured from the pane's outer width with room for a
  // scrollbar always set aside: measuring the inner width (which shrinks when a scrollbar appears)
  // made the page flicker endlessly when fitting it toggled the scrollbar on and off.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setFitWidth(Math.max(200, el.offsetWidth - 32 - SCROLLBAR_ALLOWANCE)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Scroll the focused anchor into view once per page render.
  const scrolledFor = useRef("");
  useEffect(() => {
    const key = `${anchorId}:${readingId}:${readingLine}:${page}:${zoom}`;
    if ((!readingLine && (!anchorId || !focus.data)) || scrolledFor.current === key) return;
    const el = pageRef.current?.querySelector(".pdf-hl--focus");
    if (el) {
      el.scrollIntoView({ block: "center", behavior: "auto" });
      scrolledFor.current = key;
    }
  }, [rendered, focus.data, anchorId, page, zoom, readingId, readingLine, block]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && pending && !linkOpen && !commentOpen) clearSelection();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pending, linkOpen, commentOpen, clearSelection]);

  function openLink() {
    if (!pending) return;
    setModalAnchor(null);
    setModalError(null);
    setLinkOpen(true);
    ensureAnchor(pending).then(setModalAnchor, (e: Error) => setModalError(e.message));
  }

  function openComment() {
    if (!pending) return;
    setCommentBody("");
    setCommentCategory("note");
    setCommentOpen(true);
  }

  async function submitComment() {
    if (!pending || !commentBody.trim()) return;
    setCommentSaving(true);
    try {
      const a = await ensureAnchor(pending);
      const created = await api<SourceComment>(
        `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${v}/comments`,
        {
          method: "POST",
          body: JSON.stringify({ anchor_id: a.id, body: commentBody.trim(), category: commentCategory }),
        },
      );
      qc.invalidateQueries({ queryKey: ["comments", code, label, v] });
      setCommentOpen(false);
      setCommentBody("");
      window.getSelection()?.removeAllRanges();
      clearSelection();
      message.success("Comment added");
      onSelectComment?.(created);
      window.dispatchEvent(new CustomEvent("reader:select-comment", { detail: created }));
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setCommentSaving(false);
    }
  }

  const { groups, highlights, markers, commentHighlights } = usePageMarks({
    uses: uses.data, comments: commentsList, page, anchorId, defaultClaim, focus: focus.data, pending, block, readingId, readingLine,
  });

  const focusOnPage = focus.data?.segments.filter((s) => s.page === page) ?? [];
  const focusMismatch = focus.data?.alignment?.status === "unresolved";
  const focusUnresolved =
    focusOnPage.length > 0 && (focusMismatch || focusOnPage.every((s) => s.rects.length === 0));
  const focusElsewhere = !focusOnPage.length && focus.data?.page_start ? focus.data.page_start : null;
  const focusError = focus.isError;

  const pageWidth = zoom === "fit" ? fitWidth : undefined;
  const pdfError = (
    <Alert
      type="error"
      showIcon
      title="This file could not be displayed."
      action={<Button size="small" onClick={() => setLoadAttempt((n) => n + 1)}>Retry</Button>}
    />
  );
  const pageScale = zoom === "fit" ? 1 : zoom;

  async function runSelectionAction() {
    if (!pending || !selectionAction) return;
    const sel = pending;
    setBusy("custom");
    try {
      const anchor = await ensureAnchor(sel).catch(() => null);
      await selectionAction.onSelect({ page: sel.page, text: sel.preview, start: sel.start, anchorId: anchor?.id ?? null });
      window.getSelection()?.removeAllRanges();
      clearSelection();
    } finally {
      setBusy(null);
    }
  }

  async function runMore(key: string) {
    const item = selectionAction?.more?.items.find((it) => it.key === key);
    if (!pending || !item) return;
    await item.onSelect(pending.preview);
  }

  const actions = (compact: boolean, withPassageTools = false) => (
    <PassageActions compact={compact} disabled={!pending} busy={busy} own={selectionAction} onOwn={runSelectionAction} onMore={runMore} onLink={openLink}
      onComment={openComment} onNote={() => toNote("markdown")} onTask={toTask} onWord={() => toNote("docx")} onCopy={copyCitation}
      tools={withPassageTools && pending && passageTools.buttons({ code, defaultClaim, resolve: () => ensureAnchor(pending) })} />
  );

  const commentComposerBody = (
    <CommentComposer quote={pending?.preview} category={commentCategory} onCategory={setCommentCategory}
      body={commentBody} onBody={setCommentBody} saving={commentSaving} onSave={submitComment} onCancel={() => setCommentOpen(false)} />
  );

  const passagesPanel = (
    <PassagesPanel
      page={page}
      block={block}
      onUse={(sel) => { choose(sel); setPassagesOpen(false); }}
    />
  );

  const linkModal = (
    <LinkToClaimModal
      open={linkOpen}
      code={code}
      anchor={modalAnchor}
      anchorError={modalError}
      defaultClaim={defaultClaim}
      onClose={() => setLinkOpen(false)}
      onLinked={(use) => {
        message.success(`Linked to ${use.target} (${use.direction_label})`);
        window.getSelection()?.removeAllRanges();
        clearSelection();
      }}
    />
  );

  return (
    <div className="pdf-reader">
      <PdfToolbar page={page} pages={numPages} onPage={onPageChange} zoom={zoom} onZoom={setZoom} onFind={onFind}
        passagesOpen={passagesOpen} passagesPressed={docked && passagesOpen}
        onPassages={() => setPassagesOpen(docked ? !passagesOpen : true)} extra={!readOnly && toolbarExtra} />

      {docked && passagesOpen && (
        <section className="pdf-dock" aria-label={`Passages on PDF page ${page}`}>
          <div className="pdf-dock__head">
            <span className="pdf-dock__title">
              Passages on PDF page <span className="mono">{page}</span>
            </span>
            <Button
              size="small"
              type="text"
              icon={<CloseOutlined />}
              aria-label="Close passages"
              onClick={() => setPassagesOpen(false)}
            />
          </div>
          <div className="pdf-dock__body">{passagesPanel}</div>
        </section>
      )}
      {docked && linkModal}
      {docked && commentOpen && (
        <section className="pdf-dock" aria-label="Add comment">
          <div className="pdf-dock__head">
            <span className="pdf-dock__title">Add comment · page {page}</span>
            <Button
              size="small"
              type="text"
              icon={<CloseOutlined />}
              aria-label="Close comment composer"
              onClick={() => setCommentOpen(false)}
            />
          </div>
          <div className="pdf-dock__body">{commentComposerBody}</div>
        </section>
      )}

      {(focusUnresolved || focusError) && (
        <Alert
          type={focus.isError ? "error" : "warning"}
          showIcon
          banner
          title={
            focus.isError
              ? "The linked passage is not available in this proceeding."
              : `${focusMismatch ? `Unresolved: ${focus.data?.alignment?.reason}` : "The passage's position on this page could not be drawn."} Quote: “${focus.data?.quote}”`
          }
        />
      )}
      {focusElsewhere && !focus.isError && (
        <div className="pdf-reader__note">
          The linked passage is on PDF page <span className="mono">{focusElsewhere}</span>.
          <Button size="small" type="link" onClick={() => onPageChange(focusElsewhere)}>
            Go to page {focusElsewhere}
          </Button>
        </div>
      )}
      {!readOnly && <ProcessingState
        code={code}
        label={label}
        version={v}
        run={latestRun === undefined ? text.data?.run : latestRun}
      />}

      {/* Takes focus so the arrow, Page and space keys scroll the page. */}
      <div className="pdf-reader__scroll" ref={scrollRef} tabIndex={0} role="region" aria-label={`${label}, page view`}>
        {/* Keep failed requests in the reader. React-PDF otherwise throws past its own error UI. */}
        <Document
          key={`${loadAttempt}:${file}`}
          file={file}
          suspense={false}
          options={PDF_OPTIONS}
          onLoadSuccess={(pdf) => setNumPages(pdf.numPages)}
          loading={<Spin className="pdf-reader__wait" />}
          error={pdfError}
        >
          <div className="pdf-reader__page">
            <Page
              key={page}
              suspense={false}
              error={pdfError}
              pageNumber={page}
              width={pageWidth}
              scale={pageScale}
              renderAnnotationLayer={false}
              renderTextLayer
              inputRef={pageRef}
              onRenderSuccess={() => setRendered((n) => n + 1)}
              loading={<Spin className="pdf-reader__wait" />}
            >
              <PageMarks highlights={highlights} comments={commentHighlights} markers={markers} onSelectComment={onSelectComment} />
              {pending && selBox && !readOnly && (
                <SelectionToolbar box={selBox} scrollRef={scrollRef}>
                  {actions(true)}
                </SelectionToolbar>
              )}
            </Page>
          </div>
        </Document>
        {((uses.data?.length ?? 0) > 0 || commentsList.length > 0) && (
          <PassageLegend
            className="pdf-legend"
            code={code}
            claim={defaultClaim}
            other={groups.some((g) => !g.linked)}
            overlaps={groups.some((g) => g.uses.length > 1) || markers.some((m) => m.groups.length > 1)}
            comments={commentsList.length > 0}
          />
        )}
      </div>

      {/* At the bottom: the page must not move under the pointer while text is being selected. */}
      <div className="pdf-reader__selection" aria-live="polite">
        {readOnly ? (
          <span className="pdf-reader__hint">
            {text.data?.historical && text.data.run ? `Read-only · This citation opens reading ${text.data.run.generation}.`
              : "Read-only. Nothing can be linked, commented on or cited from this copy."}
          </span>
        ) : pending ? (
          <>
            <span className="preview" title={pending.preview}>“{pending.preview}”</span>
            <Space size={4} wrap>
              {actions(true, true)}
              <Button size="small" type="text" onClick={clearSelection}>Clear</Button>
            </Space>
          </>
        ) : alignError ? (
          <span className="pdf-reader__hint is-warn">{alignError}</span>
        ) : block?.line_geometry ? (
          <span className="pdf-reader__hint">Use <b>Passages</b> to select and cite the OCR text. Highlights cover detected lines.</span>
        ) : docked ? (
          <span className="pdf-reader__hint">Select text on the page, or use <b>Passages</b>, to link, extract or cite it.</span>
        ) : null}
      </div>

      {!docked && (
        <Drawer
          title={`Passages on PDF page ${page}`}
          open={passagesOpen}
          onClose={() => setPassagesOpen(false)}
          size={420}
          getContainer={false}
          styles={{ root: { position: "absolute" } }}
        >
          {passagesPanel}
        </Drawer>
      )}
      {!docked && linkModal}
      {!readOnly && passageTools.dialog}
      {!docked && (
        <Modal
          title={`Comment on ${label} · p. ${page}`}
          open={commentOpen}
          onCancel={() => setCommentOpen(false)}
          footer={null}
          width={440}
          destroyOnHidden
        >
          {commentComposerBody}
        </Modal>
      )}
    </div>
  );
}
