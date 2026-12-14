import {
  CheckSquareOutlined,
  CloseOutlined,
  CommentOutlined,
  CopyOutlined,
  FileTextOutlined,
  FileWordOutlined,
  LeftOutlined,
  LinkOutlined,
  RightOutlined,
  UnorderedListOutlined,
  ZoomInOutlined,
  ZoomOutOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Drawer, Input, InputNumber, Modal, Select, Space, Spin, Tooltip, Typography } from "antd";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useReadOnly } from "../source/readOnly";
import { ProcessingState } from "../source/ProcessingState";
import { Document, Page } from "react-pdf";
import "react-pdf/dist/Page/TextLayer.css";
import { useNavigate } from "react-router-dom";
import { api, ApiError, fileUrl, type RunSummary } from "@caseorg/api-client/api";
import { align, cpSlice, normalizedRects, wordBoxes } from "./align";
import { useInlineForms } from "./inline";
import { LinkToClaimModal } from "./LinkToClaimModal";
import { PassagesPanel } from "./PassagesPanel";
import { groupMods, groupUses, PassageLegend, PassageMarker, type PassageGroup } from "./passageMarks";
import "./pdf.css";
import {
  citationText,
  createAnchor,
  getAnchor,
  pageTextQuery,
  sourceUses,
  type Anchor,
  type AnchorSegment,
  type PendingSelection,
  type Rect,
} from "./types";
import { PDF_OPTIONS } from "./worker";

/** Width kept free for a vertical scrollbar when fitting the page to the pane (classic scrollbars are ~15px). */
const SCROLLBAR_ALLOWANCE = 16;

export type CommentCategory = "note" | "question" | "issue" | "followup";

export const COMMENT_CATEGORIES: { value: CommentCategory; label: string; color: string }[] = [
  { value: "note", label: "Note", color: "gold" },
  { value: "question", label: "Question", color: "blue" },
  { value: "issue", label: "Issue / Discrepancy", color: "volcano" },
  { value: "followup", label: "Follow-up", color: "cyan" },
];

export interface SourceComment {
  id: number;
  proceeding: string;
  body: string;
  category: CommentCategory;
  category_label: string;
  resolved: boolean;
  saved_note_id: number | null;
  saved_note_url: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  anchor_id: number;
  anchor: {
    id: number;
    kind: Anchor["kind"];
    label: string;
    version: number;
    page_start: number | null;
    page_end: number | null;
    locator_label?: string;
    quote: string;
    description: string;
    origin: Anchor["origin"];
    segments: AnchorSegment[];
  };
}

export function listSourceComments(code: string, label: string, version: number) {
  return api<SourceComment[]>(
    `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/comments`,
  );
}

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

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
  /** Extra toolbar controls (e.g. Run OCR), placed before Passages. */
  toolbarExtra?: ReactNode;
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
  rev = 0,
  selectionAction,
  latestRun,
}: PdfReaderProps) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  // In a side panel the passage tools dock inside the reader instead of a drawer or modal.
  const docked = useInlineForms();
  const [numPages, setNumPages] = useState<number>();
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [zoom, setZoom] = useState<"fit" | number>("fit");
  const [fitWidth, setFitWidth] = useState(600);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRef = useRef<HTMLDivElement | null>(null);
  const [rendered, setRendered] = useState(0);
  const [pending, setPending] = useState<PendingSelection | null>(null);
  const [selBox, setSelBox] = useState<Rect | null>(null);
  const [alignError, setAlignError] = useState<string | null>(null);
  const [linkOpen, setLinkOpen] = useState(false);
  const [modalAnchor, setModalAnchor] = useState<Anchor | null>(null);
  const [modalError, setModalError] = useState<string | null>(null);
  const inheritedReadOnly = useReadOnly();
  const [commentOpen, setCommentOpen] = useState(false);
  const [commentBody, setCommentBody] = useState("");
  const [commentCategory, setCommentCategory] = useState<CommentCategory>("note");
  const [commentSaving, setCommentSaving] = useState(false);
  const [busy, setBusy] = useState<"extract" | "extract-docx" | "copy" | "task" | "custom" | null>(null);
  const [passagesOpen, setPassagesOpen] = useState(false);
  const anchorCache = useRef(new Map<string, Anchor>());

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

  const clearSelection = useCallback(() => {
    setPending(null);
    setSelBox(null);
    setAlignError(null);
  }, []);

  useEffect(() => clearSelection(), [page, label, v, runId, anchorId, clearSelection]);

  // Map DOM selections inside this page's text layer to stored-text offsets.
  useEffect(() => {
    let timer: number | undefined;
    // A click on the page itself (not on a button or the selection toolbar) that leaves nothing
    // selected deselects, as in any document. Clicks elsewhere keep the selection for the actions.
    let pressedOnPage = false;
    function onPress(e: PointerEvent) {
      const t = e.target as HTMLElement | null;
      pressedOnPage = !!t && !!scrollRef.current?.contains(t) && !t.closest("button, a, input, textarea, .pdf-sel-toolbar");
    }
    function check() {
      const sel = window.getSelection();
      const pageEl = pageRef.current;
      if (!pageEl) return;
      if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
        if (pressedOnPage) clearSelection();
        return;
      }
      const range = sel.getRangeAt(0);
      if (!pageEl.contains(range.startContainer) || !pageEl.contains(range.endContainer)) return;
      if (!block) {
        setPending(null);
        setAlignError("This page's stored text isn't available, so the selection can't be cited yet.");
        return;
      }
      const rects = normalizedRects(range, pageEl);
      const result = align(block.text, block.words ?? [], sel.toString(), rects);
      if (!result.ok) {
        setPending(null);
        setSelBox(null);
        setAlignError(result.reason);
        return;
      }
      setAlignError(null);
      setPending({
        page,
        start: result.start,
        end: result.end,
        preview: cpSlice(block.text, result.start, result.end),
      });
      const boxes = wordBoxes(block.words ?? [], result.start, result.end);
      const last = boxes[boxes.length - 1];
      setSelBox(last ? [Math.min(...boxes.map((b) => b[0])), last[1], last[2], last[3]] : null);
    }
    function onChange() {
      window.clearTimeout(timer);
      timer = window.setTimeout(check, 200);
    }
    document.addEventListener("selectionchange", onChange);
    document.addEventListener("pointerdown", onPress, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("selectionchange", onChange);
      document.removeEventListener("pointerdown", onPress, true);
    };
  }, [block, page, clearSelection]);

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

  async function ensureAnchor(sel: PendingSelection): Promise<Anchor> {
    if (!runId || readOnly) throw new Error("Reload the reading and select the passage again.");
    const key = `${runId}:${sel.page}:${sel.start}:${sel.end}`;
    const cached = anchorCache.current.get(key);
    if (cached) return cached;
    const a = await createAnchor(code, label, v, sel, runId);
    anchorCache.current.set(key, a);
    return a;
  }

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

  async function turnSelectionIntoTask() {
    if (!pending) return;
    setBusy("task");
    try {
      const a = await ensureAnchor(pending);
      const snippet = (a.quote || pending.preview).trim();
      const short = snippet.length > 80 ? `${snippet.slice(0, 77)}…` : snippet;
      await api(`proceedings/${code}/tasks`, {
        method: "POST",
        body: JSON.stringify({
          title: `Review ${label} p. ${a.page_start}: ${short}`,
          description: `“${snippet}” (${label} v${v}, p. ${a.page_start})`,
          evidence_label: label,
          anchor_id: a.id,
        }),
      });
      message.success(
        <span>
          Task created.{" "}
          <a
            href={`/c/${code}/tasks`}
            onClick={(e) => {
              e.preventDefault();
              navigate(`/c/${code}/tasks`);
            }}
          >
            Open tasks
          </a>
        </span>,
      );
      window.getSelection()?.removeAllRanges();
      clearSelection();
    } catch (e) {
      const unavailable =
        e instanceof ApiError && (e.status === 501 || (e.status === 404 && e.message === "Not Found"));
      if (unavailable) message.info("Tasks are not available yet");
      else message.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function extractToNote(format: "markdown" | "docx" = "markdown") {
    if (!pending) return;
    setBusy(format === "docx" ? "extract-docx" : "extract");
    try {
      const a = await ensureAnchor(pending);
      const res = await api<{ id: number; url?: string }>(`proceedings/${code}/drafts/from-source`, {
        method: "POST",
        body: JSON.stringify({ anchor_ids: [a.id], format }),
      });
      navigate(res.url ?? `/c/${code}/drafts/${res.id}`);
    } catch (e) {
      const unavailable =
        e instanceof ApiError && (e.status === 501 || (e.status === 404 && e.message === "Not Found"));
      if (unavailable) message.info("Notes are not available yet");
      else message.error((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function copyCitation() {
    if (!pending) return;
    setBusy("copy");
    try {
      const a = await ensureAnchor(pending);
      await navigator.clipboard.writeText(citationText(a, code));
      message.success("Citation copied");
    } catch (e) {
      message.error(`Could not copy the citation: ${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  }

  const groups = useMemo(() => groupUses(uses.data, defaultClaim), [uses.data, defaultClaim]);

  const highlights = useMemo(() => {
    const out: { key: string; rect: Rect; cls: string; title: string }[] = [];
    // One set of boxes per passage, however many claims it is linked to; and a box several
    // passages share is drawn once (stacked tints would darken the text), current claim first.
    const seen = new Map<string, number>();
    for (const g of [...groups].sort((a, b) => Number(b.linked) - Number(a.linked))) {
      if (g.uses.some((u) => u.anchor_id === anchorId)) continue;
      const cls = groupMods(g).map((m) => `pdf-hl--${m}`).join(" ");
      g.lead.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) => {
            const k = r.map((n) => n.toFixed(4)).join(",");
            const at = seen.get(k);
            if (at != null) {
              out[at] = { ...out[at], title: `${out[at].title}\n${g.title}` };
              return;
            }
            seen.set(k, out.length);
            out.push({ key: `a${g.anchorId}-${si}-${ri}`, rect: r, cls, title: g.title });
          }),
        );
    }
    // A passage that no longer matches its stored text is never drawn (no near-match highlighting).
    if (focus.data && focus.data.alignment?.status !== "unresolved") {
      focus.data.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) =>
            out.push({ key: `f${si}-${ri}`, rect: r, cls: "pdf-hl--focus", title: "Opened passage" }),
          ),
        );
    }
    if (readingId && readingLine && block?.words) {
      const lines = block.text.split("\n", readingLine);
      if (lines.length === readingLine) {
        const length = Array.from(lines.pop() ?? "").length;
        const start = lines.reduce((offset, line) => offset + Array.from(line).length + 1, 0);
        wordBoxes(block.words, start, start + length).forEach((r, i) =>
          out.push({ key: `reading${i}`, rect: r, cls: "pdf-hl--focus", title: "Compared line" }),
        );
      }
    }
    if (pending && block?.words) {
      wordBoxes(block.words, pending.start, pending.end).forEach((r, i) =>
        out.push({ key: `p${i}`, rect: r, cls: "pdf-hl--pending", title: "Selected passage" }),
      );
    }
    return out;
  }, [groups, focus.data, pending, block, page, anchorId, readingId, readingLine]);

  // One margin marker per line where passages start: the direction glyph for the current
  // claim, a plain tick for other claims, and a count when several links meet there.
  const markers = useMemo(() => {
    const starts: { x: number; y: number; h: number; g: PassageGroup }[] = [];
    for (const g of groups) {
      const rects = g.lead.segments.filter((s) => s.page === page).flatMap((s) => s.rects);
      if (!rects.length) continue;
      const first = rects.reduce((a, r) => (r[1] < a[1] ? r : a));
      starts.push({ x: Math.min(...rects.map((r) => r[0])), y: first[1], h: first[3] - first[1], g });
    }
    starts.sort((a, b) => a.y - b.y);
    const out: { key: string; x: number; y: number; h: number; groups: PassageGroup[] }[] = [];
    for (const s of starts) {
      const last = out[out.length - 1];
      if (last && Math.abs(s.y - last.y) < Math.max(last.h / 2, 0.004)) {
        last.groups.push(s.g);
        last.x = Math.min(last.x, s.x);
      } else {
        out.push({ key: `m${s.g.anchorId}`, x: s.x, y: s.y, h: s.h, groups: [s.g] });
      }
    }
    return out;
  }, [groups, page]);

  const commentHighlights = useMemo(() => {
    const out: { key: string; rect: Rect; comment: SourceComment; isBlue: boolean }[] = [];
    for (const c of commentsList) {
      const isBlue = c.category === "question" || c.category === "followup";
      c.anchor.segments
        .filter((s) => s.page === page)
        .forEach((s, si) =>
          s.rects.forEach((r, ri) =>
            out.push({
              key: `c${c.id}-${si}-${ri}`,
              rect: r,
              comment: c,
              isBlue,
            }),
          ),
        );
    }
    return out;
  }, [commentsList, page]);

  const focusOnPage = focus.data?.segments.filter((s) => s.page === page) ?? [];
  const focusMismatch = focus.data?.alignment?.status === "unresolved";
  const focusUnresolved =
    focusOnPage.length > 0 && (focusMismatch || focusOnPage.every((s) => s.rects.length === 0));
  const focusElsewhere = focus.data && !focusOnPage.length;
  const focusError = focus.isError;

  const zoomIndex = zoom === "fit" ? -1 : ZOOMS.indexOf(zoom);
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

  const actions = (compact: boolean) => (
    <>
      {selectionAction && (
        <Button
          size="small"
          type="primary"
          icon={selectionAction.icon}
          data-selection-action=""
          onClick={runSelectionAction}
          loading={busy === "custom"}
          disabled={!pending}
        >
          {selectionAction.label}
        </Button>
      )}
      <Button
        size="small"
        type={selectionAction ? "default" : "primary"}
        icon={<LinkOutlined />}
        onClick={openLink}
        disabled={!pending}
      >
        Link to claim
      </Button>
      <Button
        size="small"
        icon={<CommentOutlined />}
        aria-label="Comment on passage"
        onClick={openComment}
        disabled={!pending}
      >
        Comment
      </Button>
      <Button
        size="small"
        icon={<FileTextOutlined />}
        aria-label="Extract to note"
        onClick={() => extractToNote("markdown")}
        loading={busy === "extract"}
        disabled={!pending}
      >
        {compact ? "Note" : "Extract to note"}
      </Button>
      <Button
        size="small"
        icon={<CheckSquareOutlined />}
        aria-label="Turn into task"
        onClick={turnSelectionIntoTask}
        loading={busy === "task"}
        disabled={!pending}
      >
        {compact ? "Task" : "Turn into task"}
      </Button>
      <Tooltip title="Extract to a Word (.docx) note">
        <Button
          size="small"
          icon={<FileWordOutlined />}
          aria-label="Extract to Word"
          onClick={() => extractToNote("docx")}
          loading={busy === "extract-docx"}
          disabled={!pending}
        >
          Word
        </Button>
      </Tooltip>
      <Button
        size="small"
        icon={<CopyOutlined />}
        aria-label="Copy citation"
        onClick={copyCitation}
        loading={busy === "copy"}
        disabled={!pending}
      >
        {compact ? "Copy" : "Copy citation"}
      </Button>
    </>
  );

  const commentComposerBody = (
    <div style={{ display: "grid", gap: 8 }}>
      {pending && (
        <div
          className="quote pdf-dock__quote"
          style={{
            borderLeft: "3px solid #d48806",
            background: "#fffbe6",
            padding: "6px 10px",
            fontSize: 13,
            maxHeight: 96,
            overflow: "auto",
          }}
        >
          “{pending.preview}”
        </div>
      )}
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span style={{ fontSize: 12, color: "var(--c-text-2, #57606a)" }}>Category:</span>
        <Select
          size="small"
          aria-label="Comment category"
          value={commentCategory}
          onChange={setCommentCategory}
          style={{ width: 190 }}
          options={COMMENT_CATEGORIES.map((c) => ({ value: c.value, label: c.label }))}
        />
      </div>
      <Input.TextArea
        aria-label="Comment text"
        placeholder="Add a comment on this passage…"
        autoSize={{ minRows: 2, maxRows: 6 }}
        value={commentBody}
        onChange={(e) => setCommentBody(e.target.value)}
        autoFocus
      />
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
        <Button size="small" onClick={() => setCommentOpen(false)}>
          Cancel
        </Button>
        <Button
          size="small"
          type="primary"
          disabled={!commentBody.trim()}
          loading={commentSaving}
          onClick={submitComment}
        >
          Save comment
        </Button>
      </div>
    </div>
  );

  const passagesPanel = (
    <PassagesPanel
      page={page}
      block={block}
      onUse={(sel) => {
        setPending(sel);
        setAlignError(null);
        const boxes = wordBoxes(block?.words ?? [], sel.start, sel.end);
        setSelBox(boxes.length ? boxes[boxes.length - 1] : null);
        setPassagesOpen(false);
      }}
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
      <div className="pdf-reader__bar" role="toolbar" aria-label="Reader controls">
        <Button
          size="small"
          type="text"
          icon={<LeftOutlined />}
          aria-label="Previous page"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
        />
        <InputNumber
          size="small"
          aria-label="PDF page"
          min={1}
          max={numPages}
          value={page}
          controls={false}
          onChange={(n) => n && n >= 1 && (!numPages || n <= numPages) && onPageChange(n)}
          style={{ width: 48 }}
          className="num mono"
        />
        <span className="pdf-reader__of mono" aria-label={numPages ? `of ${numPages}` : undefined}>
          / {numPages ?? "…"}
        </span>
        <Button
          size="small"
          type="text"
          icon={<RightOutlined />}
          aria-label="Next page"
          disabled={!!numPages && page >= numPages}
          onClick={() => onPageChange(page + 1)}
        />
        <span className="pdf-reader__sep" aria-hidden />
        <Button
          size="small"
          type="text"
          icon={<ZoomOutOutlined />}
          aria-label="Zoom out"
          disabled={zoomIndex === 0}
          onClick={() => setZoom(zoomIndex <= 0 ? ZOOMS[1] : ZOOMS[zoomIndex - 1])}
        />
        <Button
          size="small"
          type="text"
          onClick={() => setZoom("fit")}
          aria-label="Fit page to width"
          className="mono"
          style={{ minWidth: 44, paddingInline: 4 }}
        >
          {zoom === "fit" ? "Fit" : `${Math.round(zoom * 100)}%`}
        </Button>
        <Button
          size="small"
          type="text"
          icon={<ZoomInOutlined />}
          aria-label="Zoom in"
          disabled={zoomIndex === ZOOMS.length - 1}
          onClick={() => setZoom(zoomIndex < 0 ? ZOOMS[3] : ZOOMS[zoomIndex + 1])}
        />
        <span style={{ flex: 1 }} />
        {!readOnly && toolbarExtra}
        <Tooltip title="Choose a passage from the stored text lines (keyboard friendly)">
          <Button
            size="small"
            type={docked && passagesOpen ? "default" : "text"}
            icon={<UnorderedListOutlined />}
            aria-label="Passages on this page"
            aria-expanded={passagesOpen}
            onClick={() => setPassagesOpen(docked ? !passagesOpen : true)}
          >
            Passages
          </Button>
        </Tooltip>
      </div>

      <div className="pdf-reader__selection" aria-live="polite">
        {readOnly ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {text.data?.historical && text.data.run ? `Read-only · This citation opens reading ${text.data.run.generation}.`
              : "Read-only. Nothing can be linked, commented on or cited from this copy."}
          </Typography.Text>
        ) : pending ? (
          <>
            <Typography.Text strong style={{ fontSize: 13 }}>
              Selected:
            </Typography.Text>
            <span className="preview" title={pending.preview}>
              “{pending.preview}”
            </span>
            <Space size={4} wrap>
              {actions(docked)}
              <Button size="small" type="text" onClick={clearSelection}>
                Clear
              </Button>
            </Space>
          </>
        ) : alignError ? (
          <Typography.Text type="warning" style={{ fontSize: 12 }}>
            {alignError}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {block?.line_geometry ? (
              <>Use <b>Passages</b> to select and cite the OCR text. Highlights cover detected lines.</>
            ) : (
              <>Select text on the page, or use <b>Passages</b>, to link, extract or cite it.</>
            )}
          </Typography.Text>
        )}
      </div>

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
          The linked passage is on PDF page <span className="mono">{focus.data?.page_start}</span>.
          <Button size="small" type="link" onClick={() => onPageChange(focus.data!.page_start)}>
            Go to page {focus.data?.page_start}
          </Button>
        </div>
      )}
      {!readOnly && <ProcessingState
        code={code}
        label={label}
        version={v}
        run={latestRun === undefined ? text.data?.run : latestRun}
      />}

      <div className="pdf-reader__scroll" ref={scrollRef}>
        {/* Keep failed requests in the reader. React-PDF otherwise throws past its own error UI. */}
        <Document
          key={`${loadAttempt}:${file}`}
          file={file}
          suspense={false}
          options={PDF_OPTIONS}
          onLoadSuccess={(pdf) => setNumPages(pdf.numPages)}
          loading={<Spin style={{ display: "block", margin: 48 }} />}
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
              loading={<Spin style={{ display: "block", margin: 48 }} />}
            >
              <div className="pdf-hl-layer" aria-hidden>
                {highlights.map((h) => (
                  <div
                    key={h.key}
                    className={`pdf-hl ${h.cls}`}
                    title={h.title}
                    style={{
                      left: `${h.rect[0] * 100}%`,
                      top: `${h.rect[1] * 100}%`,
                      width: `${(h.rect[2] - h.rect[0]) * 100}%`,
                      height: `${(h.rect[3] - h.rect[1]) * 100}%`,
                    }}
                  />
                ))}
                {commentHighlights.map((ch) => (
                  <div
                    key={ch.key}
                    role="button"
                    tabIndex={-1}
                    className={`pdf-hl pdf-hl--comment${ch.isBlue ? " pdf-hl--question" : ""}${ch.comment.resolved ? " pdf-hl--resolved" : ""}`}
                    title={`${ch.comment.category_label}: ${ch.comment.body}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelectComment?.(ch.comment);
                      window.dispatchEvent(new CustomEvent("reader:select-comment", { detail: ch.comment }));
                    }}
                    style={{
                      left: `${ch.rect[0] * 100}%`,
                      top: `${ch.rect[1] * 100}%`,
                      width: `${(ch.rect[2] - ch.rect[0]) * 100}%`,
                      height: `${(ch.rect[3] - ch.rect[1]) * 100}%`,
                    }}
                  />
                ))}
                {markers.map((m) => (
                  <PassageMarker
                    key={m.key}
                    groups={m.groups}
                    className="pdf-mark"
                    style={{
                      left: `max(2px, calc(${m.x * 100}% - 30px))`,
                      top: `${(m.y + Math.min(m.h, 0.02) / 2) * 100}%`,
                    }}
                  />
                ))}
              </div>
              {pending && selBox && !readOnly && (
                <div
                  className="pdf-sel-toolbar"
                  style={{ left: `${Math.min(selBox[0], 0.6) * 100}%`, top: `${selBox[3] * 100}%` }}
                  onMouseDown={(e) => e.preventDefault()}
                >
                  {actions(true)}
                </div>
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
