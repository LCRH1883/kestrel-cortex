import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type EvidenceDetail, type Proceeding } from "@caseorg/api-client/api";
import { listSourceComments, type SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import { getAnchor, pageTextQuery, sourceUses, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ReadOnlyContext } from "@caseorg/viewers/source/readOnly";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { transcriptLines } from "@caseorg/viewers/source/transcriptHref";
import { opensText, pinsReading, sectionMatch } from "@caseorg/viewers/source/readerPins";
import { readerQuery, type SectionBlock } from "@caseorg/viewers/source/types";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import "../evidence/dense.css";
import "./reader.css";
import { chatReaderTarget, readerAnchorId } from "./chatReaderTarget";
import { CapturePassageTools, useEventCapture } from "./capture/EventCapture";
import { NewNameModal } from "./capture/NewNameModal";
import { DocumentComparison } from "./DocumentComparison";
import { OcrCitationReview, ocrCitationReviewKey } from "./OcrCitationReview";
import { PdfLayoutDialog } from "./PdfLayoutPreview";
import { PdfReadingReview, useCanReviewReading } from "./PdfReadingReview";
import { ReaderHeader } from "./ReaderHeader";
import { useReaderLeft } from "./readerLeft";
import { usePassageMenu, selectionMenuItems } from "./readerMenus";
import { readerLeftParts, readerRightTabs } from "./readerPanels";
import { useReaderSelectionAction } from "./readerSelectionAction";
import { useReadingProgress } from "./useReadingProgress";

/**
 * Reader: /c/:code/read/:label?v=&page=&anchor=&claim= (search and binder hits land here).
 * Left: pages, linked passages, outline and find (paged sources) or passages and outline (sections).
 * Centre: the viewer for the version's kind (PDF, Word as fixed PDF, HTML, Markdown, image).
 * Right: the opened passage (or what the page is linked to), its details, comments, uses and copies.
 */
export function ReaderPage() {
  const { code, label } = useParams();
  const [params] = useSearchParams();
  return <Reader key={JSON.stringify([code, label, params.get("v"), params.get("from"), params.get("reading")])} />;
}

/** Kinds with no stored text a citation could have been made from. */
const NO_CITED_TEXT = ["chat", "email", "mailbox", "audio", "video"];

function Reader() {
  const { code = "", label: routeLabel = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const centre = useRef<HTMLDivElement>(null);
  const left = useReaderLeft();
  const [rightTab, setRightTab] = useState("passage");
  const [selectedCommentId, setSelectedCommentId] = useState<number>();
  const [readingRevision, setReadingRevision] = useState<number>();
  const [citationReviewOpen, setCitationReviewOpen] = useState(params.get("check") === "1");
  const [layoutOpen, setLayoutOpen] = useState(false);
  const [readingReviewOpen, setReadingReviewOpen] = useState(false);
  const cache = useQueryClient();
  const { message } = AntApp.useApp();
  const selectionMenu = useContextMenuAt();
  const [newName, setNewName] = useState<string | null>(null);
  // ?from=<case>: opened from a linked case's "In linked cases" panel, to read this case's copy only.
  const from = params.get("from") ?? undefined;
  const passageMenu = usePassageMenu(code, from);
  const capture = useEventCapture(code, () => setRightTab("event"));
  const detail = useQuery({
    queryKey: ["evidence", code, routeLabel],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${encodeURIComponent(routeLabel)}`),
  });

  const label = detail.data?.label ?? routeLabel;

  // Both cases' names for the read-only banner (the shared case list).
  const cases = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings"), enabled: !!from });
  const caseName = (c?: string) => cases.data?.find((x) => x.code === c)?.label || c;

  const versions = detail.data?.versions ?? [];
  const v = Number(params.get("v")) || versions[versions.length - 1]?.number;
  const page = Number(params.get("page")) || 1;
  const readingId = Number(params.get("reading")) || undefined;
  const readingLine = readingId ? Number(params.get("line")) || undefined : undefined;
  const readingPassage = readingId ? Number(params.get("passage")) || undefined : undefined;
  const anchorParam = readingId ? null : params.get("anchor");
  const requestedAnchor = readerAnchorId(anchorParam);
  const claim = params.get("claim") ?? undefined;
  // ?ai=1: opened from a quote in an AI answer (CF7).
  const fromAnswer = params.get("ai") === "1";
  const version = versions.find((x) => x.number === v);
  const kind = version?.reader_kind ?? version?.kind;
  const pinnedSection = pinsReading(kind);
  const rowId = Number(params.get("row")) || undefined;
  const searchHit = readingId || rowId || anchorParam ? undefined : params.get("hit") ?? undefined;
  const [pdfFor, selectPdf] = useState<number | string>();
  useEffect(() => selectPdf(undefined), [requestedAnchor, searchHit]);
  const focus = useQuery({
    queryKey: ["anchor", code, requestedAnchor],
    queryFn: () => getAnchor(code, requestedAnchor!),
    enabled: !!requestedAnchor && !!version,
  });
  // Never highlight or edit a passage belonging to a different source or version.
  const passage = focus.isSuccess && focus.data.label === label && focus.data.version === v ? focus.data : undefined;
  const anchor = passage?.id;
  const ownAction = useReaderSelectionAction({ code, label, version: v });

  // Same query keys as the viewers, so these share their cache.
  const uses = useQuery({
    queryKey: ["uses", code, label, v],
    queryFn: () => sourceUses(code, label, v!),
    enabled: !!version,
  });
  const comments = useQuery({
    queryKey: ["comments", code, label, v],
    queryFn: () => listSourceComments(code, label, v!),
    enabled: !!version,
  });
  const model = useQuery({
    ...readerQuery(code, label, v!, kind, requestedAnchor, rowId, readingId),
    enabled: !!version && kind !== "pdf",
  });
  const textOpen = opensText(kind, passage ?? sectionMatch(model.data, searchHit), pdfFor);
  // Observe the same text as the PDF viewer. The viewer owns the network request.
  const pdf = useQuery({ ...pageTextQuery(code, label, v!, page, anchor, readingId), enabled: false });
  const pinnedPdf = kind === "pdf" && (!!requestedAnchor || !!readingId);
  const historical = !!readingId || !!model.data?.historical || (pinnedPdf && !!pdf.data?.historical);
  const pageTextSample = pdf.data?.blocks[0]?.text.slice(0, 1000).trim() ?? "";
  const weakPageText = pdf.isSuccess && (pageTextSample.length < 32 || /\uFFFD/.test(pageTextSample));
  const readOnly = !!from || historical || (pinnedSection && !!(requestedAnchor || rowId) && !model.isSuccess)
    || (pinnedPdf && (!anchor || !pdf.isSuccess));
  const paged = kind === "pdf" || (kind === "docx" && !!model.data?.rendition && !textOpen);
  // Viewing a linked case, a previous reading or a text passage must not mark a current PDF page as seen.
  const reading = useReadingProgress(code, label, version?.number, page, paged && !readOnly);

  const runId = pdf.data?.run?.id;
  const canReviewReading = useCanReviewReading({ code, label, version: v ?? 0, page, runId,
    enabled: !readOnly && kind === "pdf" && !!version });

  const latestRunId = kind === "pdf" ? pdf.data?.run?.id : model.data?.latest_run?.id;
  const latestRunStatus = kind === "pdf" ? pdf.data?.run?.status : model.data?.latest_run?.status;
  useEffect(() => {
    if (latestRunStatus === "ready" && v) {
      void cache.invalidateQueries({ queryKey: ocrCitationReviewKey(code, label, v) });
    }
  }, [cache, code, label, v, latestRunId, latestRunStatus]);

  useEffect(() => {
    function onSelectComment(e: Event) {
      const detail = (e as CustomEvent<SourceComment>).detail;
      if (!detail || detail.anchor.label !== label || detail.anchor.version !== v) return;
      setSelectedCommentId(detail.id);
      setRightTab("comments");
    }
    window.addEventListener("reader:select-comment", onSelectComment);
    return () => window.removeEventListener("reader:select-comment", onSelectComment);
  }, [label, v]);

  if (detail.isPending) return <div className="pad"><Skeleton active /></div>;
  if (detail.isError) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? `${label} is not available in ${code}` : "Could not open this source"}
        subTitle={notFound ? undefined : detail.error.message}
        extra={<>
          {!notFound && <Button onClick={() => detail.refetch()}>Retry</Button>}
          <Button onClick={() => navigate(`/c/${code}/evidence`)}>Back to evidence</Button>
        </>}
      />
    );
  }
  // A linked case's chat stays in the read-only reader. Other chat links open the cited parse in Chats.
  if (kind === "chat" && !readOnly && v) {
    const target = chatReaderTarget(label, v, anchorParam, {
      pending: focus.isPending,
      anchor: focus.isSuccess ? focus.data : undefined,
    });
    if (target.state === "pending") return <div className="pad"><Skeleton active /></div>;
    if (target.state === "unavailable") {
      return (
        <Result status="warning" title="This chat passage is unavailable."
          extra={<Link to={chatUrl(code, label, { v })} replace>Open chat</Link>} />
      );
    }
    return <Navigate to={chatUrl(code, label, target.at)} replace />;
  }

  // A passage in a plain-text transcript opens its lines there; this reader cannot show the file.
  // A linked case's copy stays here, read-only.
  if (!from && (kind === "other" || kind === "markdown") && requestedAnchor) {
    if (focus.isPending) return <div className="pad"><Skeleton active /></div>;
    const lines = transcriptLines(code, passage);
    if (lines) return <Navigate to={lines.href} replace />;
  }

  function setQuery(patch: Record<string, string | null>, replace = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if ("v" in patch || "anchor" in patch) {
          next.delete("hit");
          next.delete("row");
          next.delete("cell");
        }
        for (const [k, val] of Object.entries(patch)) {
          if (val == null) next.delete(k);
          else next.set(k, val);
        }
        return next;
      },
      { replace },
    );
  }
  const setPage = (p: number) => setQuery({ page: String(p), line: null });

  const pageRun = pinnedPdf && pdf.isSuccess ? pdf.data.run : version?.extraction;
  const pageCount = kind === "docx" ? model.data?.run?.page_count ?? 0
    : pageRun?.page_count ?? model.data?.run?.page_count ?? 0;
  const useList = uses.isSuccess ? readOnly ? uses.data.map((u) => ({ ...u, can_delete: false })) : uses.data : [];
  const usesError = uses.isError && (
    <Alert type="error" title="Could not load passage links" description={uses.error.message}
      action={<Button size="small" onClick={() => uses.refetch()}>Retry</Button>} />
  );

  function openPassage(u: EvidenceUse) {
    setQuery({ anchor: String(u.anchor_id), claim: null, ...(u.page_start ? { page: String(u.page_start) } : {}) }, false);
    setRightTab("passage");
  }

  function scrollToBlock(b: SectionBlock) {
    const root = centre.current;
    if (!root) return;
    const targets = [
      `[data-block-id="${b.id}"]`,
      b.line_start ? `.md-rendered [data-line="${b.line_start}"]` : "",
      b.line_start ? `.md-source [data-n="${b.line_start}"]` : "",
    ].filter(Boolean);
    for (const sel of targets) root.querySelectorAll(sel).forEach((el) => el.scrollIntoView({ block: "start" }));
  }

  const commentList = comments.data ?? [];
  function jumpToComment(c: SourceComment) {
    setSelectedCommentId(c.id);
    setQuery(
      { anchor: String(c.anchor_id), claim: null, ...(c.anchor.page_start ? { page: String(c.anchor.page_start) } : {}) },
      false,
    );
  }

  const shared = { code, label, from, readOnly, version, page, paged, anchor, uses: useList, usesError, usesLoading: uses.isPending && !!version,
    openPassage };
  const leftParts = readerLeftParts({ ...shared, pageCount, ocrPages: pageRun?.ocr_pages ?? [], seen: reading?.seen, readingId,
    blocks: model.data?.blocks, passageMenu, setPage, scrollToBlock, findAsked: left.findAsked });
  const rightTabs = readerRightTabs({ ...shared, detail: detail.data, passage, claim, fromAnswer,
    anchorState: requestedAnchor && version && !passage ? (focus.isPending ? "pending" : focus.isError ? "unavailable" : "elsewhere") : undefined,
    eventTab: readOnly ? null : capture.tab, comments: { list: commentList, loading: comments.isPending, selected: selectedCommentId, onJump: jumpToComment },
    onClearPassage: () => setQuery({ anchor: null, claim: null }),
    onCheckPassage: (target) => {
      // Passages of a replaced file are checked on the version that replaced it (a new version remounts the reader).
      if (target === v) setCitationReviewOpen(true);
      else setQuery({ v: String(target), page: null, anchor: null, claim: null, reading: null, check: "1" }, false);
    },
    onPage: (n) => setQuery({ page: String(n), anchor: historical && anchor ? String(anchor) : null }),
    onVersion: (n) => setQuery({ v: String(n), page: "1", anchor: null, claim: null, reading: null,
      line: null, passage: null, compare: null, other: null, other_version: null }, false) });

  // Less frequent actions sit under ⋯ in the header, after the one main action (Check with AI).
  const layoutRun = kind === "pdf" && pdf.isSuccess && pdf.data.run?.status === "ready" ? pdf.data.run.id : null;
  const moreItems: ContextMenuItem[] = readOnly ? [] : [
    ...(canReviewReading ? [{ key: "reading", label: "Review page reading…", onSelect: () => setReadingReviewOpen(true) }] : []),
    ...(kind === "pdf" || kind === "docx"
      ? [{ key: "compare", label: "Compare versions", onSelect: () => setQuery({ compare: "1" }, false) }]
      : []),
    ...(layoutRun != null && version
      ? [{ key: "layout", label: "Compare page layout…", onSelect: () => setLayoutOpen(true) }]
      : []),
  ];

  return (
    <Workspace
      id="reader"
      limits={{ left: { def: 240 }, right: { def: 380 } }}
      reveal={{
        left: left.findAsked,
        centre: JSON.stringify([code, label, v, page, requestedAnchor, rowId, searchHit]),
        right: capture.state ? `${capture.state.revision}:${selectedCommentId ?? ""}` : selectedCommentId,
        inlineRight: anchor,
      }}
      left={left.panel(leftParts)}
      right={{ label: "Passage and details", popOut: from ? undefined : { kind: "file", code, id: label }, tabs: rightTabs, activeTab: rightTabs.some((t) => t.key === rightTab) ? rightTab : "passage", onTabChange: setRightTab }}
    >
      <ReaderHeader code={code} label={label} title={detail.data.title} version={v} kind={kind} reading={reading} menu={moreItems}
        canAsk={!readOnly && !!version}
        onLatest={historical ? () => setQuery({ anchor: null, claim: null, reading: null, line: null, passage: null,
          page: kind === "pdf" ? String(page) : null }, false) : undefined} />
      {readingReviewOpen && canReviewReading && version && (
        <PdfReadingReview code={code} label={label} version={version.number} page={page} runId={runId}
          sparse={weakPageText} close={() => setReadingReviewOpen(false)}
          onPublish={async (run, affectedCitations) => {
            setReadingRevision(run);
            if (anchor) setQuery({ anchor: null, claim: null }, false);
            await Promise.all([
              cache.invalidateQueries({ queryKey: ["pageText", code, label, v] }),
              cache.invalidateQueries({ queryKey: ocrCitationReviewKey(code, label, version.number) }),
              cache.invalidateQueries({ queryKey: ["reader", code, label, v] }),
              cache.invalidateQueries({ queryKey: ["evidence", code, routeLabel] }),
              cache.invalidateQueries({ queryKey: ["search", code] }),
            ]);
            if (affectedCitations > 0) setCitationReviewOpen(true);
            message.success("Current PDF reading updated.");
          }} />
      )}
      {!from && version && !NO_CITED_TEXT.includes(version.kind) && (
        <OcrCitationReview key={version.number} code={code} label={label} version={version.number}
          pageCount={kind === "image" ? 1 : (kind === "pdf" ? pdf.data?.run?.page_count : null) ?? version.extraction?.page_count ?? null} open={citationReviewOpen}
          setOpen={(open) => { setCitationReviewOpen(open); if (!open && params.has("check")) setQuery({ check: null }); }} />
      )}
      {layoutRun != null && layoutOpen && version && (
        <PdfLayoutDialog key={`${page}:${layoutRun}`} code={code} label={label} version={version.number} page={page}
          runId={layoutRun} close={() => setLayoutOpen(false)} />
      )}
      {from && (
        <Alert
          type="info"
          showIcon
          banner
          title={
            <>
              Read-only: how {label} is used in {caseName(code)}. Opened from{" "}
              <Link to={`${evidenceUrl(encodeURIComponent(from!), label)}?tab=linked-cases`}>{caseName(from)}</Link>; nothing here
              can be changed.
            </>
          }
        />
      )}
      {!version ? (
        <Alert type="warning" showIcon banner title={v ? `Version ${v} of ${label} is not available in ${code}.` : "No available version."}
          action={versions.length ? <Button onClick={() => setQuery({ v: null, page: null, anchor: null, claim: null, reading: null })}>Open latest version</Button> : undefined} />
      ) : (
        <div
          ref={centre}
          className="rd-centre"
          {...selectionMenu.bind(() => selectionMenuItems(centre.current, message, readOnly ? {} : { newName: setNewName }))}
        >
          <ReadOnlyContext.Provider value={readOnly}>
          <CapturePassageTools capture={capture}>
          <SourceViewer
            key={`${code}:${label}:${v}`}
            code={code}
            label={label}
            version={v}
            kind={kind ?? version.kind}
            rowId={rowId}
            cell={params.get("cell") ?? undefined}
            page={page}
            anchorId={pinnedSection ? requestedAnchor : anchor}
            sectionView={{ pdfFor, selectPdf }}
            readingId={readingId}
            readingLine={readingLine}
            readingPassage={readingPassage}
            searchHit={searchHit}
            readingRevision={readingRevision}
            onPageChange={setPage}
            onFind={pageCount ? left.find : undefined}
            defaultClaim={claim}
            selectionAction={readOnly ? undefined : ownAction}
          />
          </CapturePassageTools>
          </ReadOnlyContext.Provider>
          {selectionMenu.menu}
        </div>
      )}
      <NewNameModal code={code} text={newName} onClose={() => setNewName(null)} />
      {!readOnly && version && (kind === "pdf" || kind === "docx") && params.get("compare") === "1" &&
        <DocumentComparison code={code} left={{ label, version: version.number }}
          right={params.get("other") && Number(params.get("other_version"))
            ? { label: params.get("other")!, version: Number(params.get("other_version")) } : undefined}
          choose={(other) => setQuery({ other: other?.label ?? null, other_version: other ? String(other.version) : null })}
          close={() => setQuery({ compare: null, other: null, other_version: null })} />}
    </Workspace>
  );
}
