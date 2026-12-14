import { LeftOutlined, RobotOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type EvidenceDetail, type Proceeding } from "@caseorg/api-client/api";
import { listSourceComments, type SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import { getAnchor, pageTextQuery, sourceUses, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { Workspace, type PanelTab } from "@caseorg/ui/shell/Workspace";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ReadOnlyContext } from "@caseorg/viewers/source/readOnly";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { readerQuery, type SectionBlock } from "@caseorg/viewers/source/types";
import { chatUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { kindLabel } from "../evidence/kinds";
import "../evidence/dense.css";
import "./reader.css";
import { FindInPages, OutlineList, PagesList, PassagesList } from "./ReaderLists";
import { DocumentComparison } from "./DocumentComparison";
import { PdfLayoutPreview } from "./PdfLayoutPreview";
import { PdfReadingReview } from "./PdfReadingReview";
import { CommentsPanel, DetailsTab, LinkedClaimsTab, PassageTab } from "./ReaderSide";
import { LinkedCasesTab } from "../evidence/LinkedCasesTab";
import { usePassageMenu, selectionMenuItems } from "./readerMenus";
import { useReaderSelectionAction } from "./readerSelectionAction";

/**
 * Reader: /c/:code/read/:label?v=&page=&anchor=&claim= (search and binder hits land here).
 * Left: pages, linked passages and find (paged sources) or passages and outline (sections).
 * Centre: the viewer for the version's kind (PDF, Word as fixed PDF, HTML, Markdown, image).
 * Right: the opened passage, the allegations this source is linked to, and its details.
 */
export function ReaderPage() {
  const { code, label } = useParams();
  const [params] = useSearchParams();
  return <Reader key={JSON.stringify([code, label, params.get("v"), params.get("from"), params.get("reading")])} />;
}

function Reader() {
  const { code = "", label: routeLabel = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const centre = useRef<HTMLDivElement>(null);
  const [leftTab, setLeftTab] = useState<string>();
  const [rightTab, setRightTab] = useState("passage");
  const [selectedCommentId, setSelectedCommentId] = useState<number>();
  const [readingRevision, setReadingRevision] = useState<number>();
  const cache = useQueryClient();
  const { message } = AntApp.useApp();
  const selectionMenu = useContextMenuAt();
  // ?from=<case>: opened from a linked case's "In linked cases" panel, to read this case's copy only.
  const from = params.get("from") ?? undefined;
  const passageMenu = usePassageMenu(code, from);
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
  const requestedAnchor = readingId ? undefined : Number(params.get("anchor")) || undefined;
  const claim = params.get("claim") ?? undefined;
  const version = versions.find((x) => x.number === v);
  const kind = version?.kind;
  const sheet = kind === "xlsx" || kind === "csv";
  const rowId = Number(params.get("row")) || undefined;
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
  // Observe the same text as the PDF viewer. The viewer owns the network request.
  const pdf = useQuery({ ...pageTextQuery(code, label, v!, page, anchor, readingId), enabled: false });
  const pinnedPdf = kind === "pdf" && (!!requestedAnchor || !!readingId);
  const historical = !!readingId || !!model.data?.historical || (pinnedPdf && !!pdf.data?.historical);
  const pageTextSample = pdf.data?.blocks[0]?.text.slice(0, 1000).trim() ?? "";
  const weakPageText = pdf.isSuccess && (pageTextSample.length < 32 || /\uFFFD/.test(pageTextSample));
  const readOnly = !!from || historical || (sheet && !!(requestedAnchor || rowId) && !model.isSuccess)
    || (pinnedPdf && (!anchor || !pdf.isSuccess));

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

  if (detail.isPending) return <Skeleton active style={{ padding: 24 }} />;
  // Chat exports are read message by message in Chats; a cited passage opens there with its messages selected.
  // (A linked case's chat stays here, read-only: Chats has no read-only mode.)
  if (kind === "chat" && !readOnly) return <Navigate to={chatUrl(code, label, { v, anchor })} replace />;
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

  function setQuery(patch: Record<string, string | null>, replace = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if ("v" in patch || "anchor" in patch) {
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

  const paged = kind === "pdf" || (kind === "docx" && !!model.data?.rendition);
  const pageRun = pinnedPdf && pdf.isSuccess ? pdf.data.run : version?.extraction;
  const pageCount = pageRun?.page_count ?? model.data?.run?.page_count ?? 0;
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

  const passages = usesError || (
    <PassagesList
      code={code}
      uses={useList}
      loading={uses.isPending && !!version}
      anchor={anchor}
      onSelect={openPassage}
      menu={(group) => passageMenu(group, () => openPassage(group[0]))}
      empty={readOnly ? "No passages linked in this version." : "Select text in the document to link a passage."}
    />
  );
  const leftTabs: PanelTab[] = paged
    ? [
        ...(pageCount
          ? [
              {
                key: "pages",
                label: "Pages",
                children: (
                  <PagesList
                    count={pageCount}
                    page={page}
                    ocrPages={pageRun?.ocr_pages ?? []}
                    uses={useList}
                    onPage={setPage}
                  />
                ),
              },
            ]
          : []),
        { key: "passages", label: "Passages", children: passages },
        ...(pageCount && version
          ? [
              {
                key: "find",
                label: "Find",
                children: (
                  <FindInPages code={code} label={label} version={version.number} anchor={anchor} reading={readingId}
                    count={pageCount} page={page} onPage={setPage} />
                ),
              },
            ]
          : []),
      ]
    : [
        { key: "passages", label: "Passages", children: passages },
        ...(model.data?.blocks.some((b) => b.type === "heading")
          ? [{ key: "outline", label: "Outline", children: <OutlineList blocks={model.data.blocks} onSelect={scrollToBlock} /> }]
          : []),
      ];
  const activeLeft = leftTabs.some((t) => t.key === leftTab) ? leftTab : leftTabs[0]?.key;

  const commentList = comments.data ?? [];

  function jumpToComment(c: SourceComment) {
    setSelectedCommentId(c.id);
    setQuery(
      { anchor: String(c.anchor_id), claim: null, ...(c.anchor.page_start ? { page: String(c.anchor.page_start) } : {}) },
      false,
    );
  }

  const linkedCount = useList.length;
  const rightTabs: PanelTab[] = [
    {
      key: "passage",
      label: "Passage",
      children: usesError || (
        requestedAnchor && version && !passage ? (
          focus.isPending ? <Skeleton active /> :
            <Alert type="warning" title={focus.isError ? "This passage is unavailable." : "This passage belongs to another file or version."}
              action={<Button size="small" onClick={() => setQuery({ anchor: null, claim: null })}>Clear passage</Button>} />
        ) : <PassageTab code={code} passage={passage} uses={useList} defaultClaim={claim} from={from} readOnly={readOnly} />
      ),
    },
    {
      key: "details",
      label: "Details",
      children: (
        <DetailsTab
          readOnly={readOnly}
          code={code}
          detail={detail.data}
          version={version}
          page={page}
          paged={paged}
          onVersion={(n) => setQuery({ v: String(n), page: "1", anchor: null, claim: null, reading: null,
            line: null, passage: null, compare: null, other: null, other_version: null }, false)}
        />
      ),
    },
    // Comments can be added and changed, and "In linked cases" can approve items: neither belongs in a read-only copy.
    ...(readOnly ? [] : [{
      key: "comments",
      label: (
        <span>
          Comments{commentList.length ? <span className="muted num"> ({commentList.length})</span> : null}
        </span>
      ),
      children: version ? (
        <CommentsPanel
          code={code}
          label={label}
          version={version.number}
          comments={commentList}
          loading={comments.isPending}
          selectedCommentId={selectedCommentId}
          onJumpToComment={jumpToComment}
        />
      ) : null,
    }]),
    {
      key: "linked",
      label: (
        <span>
          Uses{linkedCount ? <span className="muted num"> {linkedCount}</span> : null}
        </span>
      ),
      children: usesError || (
        <LinkedClaimsTab
          from={from}
          code={code}
          uses={useList}
          loading={uses.isPending && !!version}
          anchorId={anchor}
          onSelect={openPassage}
        />
      ),
    },
    ...(readOnly ? [] : [{ key: "linked-cases", label: "Linked cases", children: <LinkedCasesTab code={code} label={label} /> }]),
  ];

  const where =
    kind === "pdf"
      ? `PDF page ${page}`
      : kind === "docx"
        ? `Word · fixed PDF page ${page}`
        : kind === "html"
          ? "HTML · sanitized preview"
          : kindLabel(kind);

  return (
    <Workspace
      id="reader"
      limits={{ left: { def: 240 }, right: { def: 360 } }}
      reveal={{
        centre: JSON.stringify([code, label, v, page, requestedAnchor, rowId]),
        right: selectedCommentId,
        inlineRight: anchor,
      }}
      left={{ label: "Pages and passages", tabs: leftTabs, activeTab: activeLeft, onTabChange: setLeftTab }}
      right={{ label: "Passage and details", tabs: rightTabs, activeTab: rightTabs.some((t) => t.key === rightTab) ? rightTab : "passage", onTabChange: setRightTab }}
    >
      <Toolbar>
        <Button
          size="small"
          type="text"
          icon={<LeftOutlined />}
          onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(evidenceUrl(code, label)))}
        >
          Back
        </Button>
        <span className="mono" style={{ fontWeight: 600 }}>
          {label}
        </span>
        <span
          style={{ flex: "1 1 120px", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
          title={detail.data.title}
        >
          {detail.data.title}
        </span>
        <span className="muted num" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
          v{v} · {where}
        </span>
        {historical && (
          <Button size="small" onClick={() => setQuery({ anchor: null, claim: null, reading: null, line: null, passage: null }, false)}>Open latest reading</Button>
        )}
        {!readOnly && (kind === "pdf" || kind === "docx") && <Button size="small"
          onClick={() => setQuery({ compare: "1" }, false)}>Compare versions</Button>}
        {!readOnly && kind === "pdf" && version && pdf.isSuccess && pdf.data.run?.status === "ready" && (
          <PdfLayoutPreview key={`${page}:${pdf.data.run.id}`} code={code} label={label}
            version={version.number} page={page} runId={pdf.data.run.id} />
        )}
        {!readOnly && kind === "pdf" && version && (
          <PdfReadingReview code={code} label={label} version={version.number} page={page}
            runId={pdf.data?.run?.id}
            sparse={weakPageText}
            onPublish={async (run) => {
              setReadingRevision(run);
              if (anchor) setQuery({ anchor: null, claim: null }, false);
              await Promise.all([
                cache.invalidateQueries({ queryKey: ["pageText", code, label, v] }),
                cache.invalidateQueries({ queryKey: ["reader", code, label, v] }),
                cache.invalidateQueries({ queryKey: ["evidence", code, routeLabel] }),
                cache.invalidateQueries({ queryKey: ["search", code] }),
              ]);
              message.success("Current PDF reading updated. Existing citations keep their original reading.");
            }} />
        )}
        {!readOnly && version && (
          <Button
            size="small"
            icon={<RobotOutlined />}
            onClick={() => {
              const prompt =
                `Review ${label} v${v} ("${detail.data.title}"): ` +
                `summarize the key facts, dates, and issues in this document with inline page citations.`;
              navigate(`/c/${encodeURIComponent(code)}/ai?tab=runs&prompt=${encodeURIComponent(prompt)}`);
            }}
          >
            Check with AI
          </Button>
        )}
      </Toolbar>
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
          style={{ flex: 1, minHeight: 0 }}
          {...selectionMenu.bind(() => selectionMenuItems(centre.current, message))}
        >
          <ReadOnlyContext.Provider value={readOnly}>
          <SourceViewer
            key={`${code}:${label}:${v}`}
            code={code}
            label={label}
            version={v}
            kind={version.kind}
            rowId={rowId}
            cell={params.get("cell") ?? undefined}
            page={page}
            anchorId={sheet ? requestedAnchor : anchor}
            readingId={readingId}
            readingLine={readingLine}
            readingPassage={readingPassage}
            readingRevision={readingRevision}
            onPageChange={setPage}
            defaultClaim={claim}
            selectionAction={readOnly ? undefined : ownAction}
          />
          </ReadOnlyContext.Provider>
          {selectionMenu.menu}
        </div>
      )}
      {!readOnly && version && (kind === "pdf" || kind === "docx") && params.get("compare") === "1" &&
        <DocumentComparison code={code} left={{ label, version: version.number }}
          right={params.get("other") && Number(params.get("other_version"))
            ? { label: params.get("other")!, version: Number(params.get("other_version")) } : undefined}
          choose={(other) => setQuery({ other: other?.label ?? null, other_version: other ? String(other.version) : null })}
          close={() => setQuery({ compare: null, other: null, other_version: null })} />}
    </Workspace>
  );
}
