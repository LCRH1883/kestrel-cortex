import { LeftOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type EvidenceDetail } from "@caseorg/api-client/api";
import { listSourceComments, type SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import { sourceUses, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { Workspace, type PanelTab } from "@caseorg/ui/shell/Workspace";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { SourceViewer } from "@caseorg/viewers/source/SourceViewer";
import { readerModel, type SectionBlock } from "@caseorg/viewers/source/types";
import { kindLabel } from "../evidence/kinds";
import "../evidence/dense.css";
import "./reader.css";
import { FindInPages, OutlineList, PagesList, PassagesList } from "./ReaderLists";
import { CommentsPanel, DetailsTab, LinkedClaimsTab, PassageTab } from "./ReaderSide";
import { evidenceUseItems, selectionMenuItems } from "./readerMenus";

/**
 * Reader: /c/:code/read/:label?v=&page=&anchor=&claim= (search and binder hits land here).
 * Left: pages, linked passages and find (paged sources) or passages and outline (sections).
 * Centre: the viewer for the version's kind (PDF, Word as fixed PDF, HTML, Markdown, image).
 * Right: the opened passage, the allegations this source is linked to, and its details.
 */
export function ReaderPage() {
  const { code = "", label = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const centre = useRef<HTMLDivElement>(null);
  const [leftTab, setLeftTab] = useState<string>();
  const [rightTab, setRightTab] = useState("passage");
  const [selectedCommentId, setSelectedCommentId] = useState<number>();
  const { message } = AntApp.useApp();
  const selectionMenu = useContextMenuAt();
  const detail = useQuery({
    queryKey: ["evidence", code, label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${encodeURIComponent(label)}`),
  });

  const versions = detail.data?.versions ?? [];
  const v = Number(params.get("v")) || versions[versions.length - 1]?.number;
  const page = Number(params.get("page")) || 1;
  const anchor = Number(params.get("anchor")) || undefined;
  const claim = params.get("claim") ?? undefined;
  const version = versions.find((x) => x.number === v);
  const kind = version?.kind;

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
    queryKey: ["reader", code, label, v],
    queryFn: () => readerModel(code, label, v!),
    enabled: !!version && kind !== "pdf",
  });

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
  if (detail.isError) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? `${label} is not available in ${code}` : "Could not open this source"}
        subTitle={notFound ? undefined : detail.error.message}
        extra={<Button onClick={() => navigate(`/c/${code}`)}>Back to claims</Button>}
      />
    );
  }

  function setQuery(patch: Record<string, string | null>, replace = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, val] of Object.entries(patch)) {
          if (val == null) next.delete(k);
          else next.set(k, val);
        }
        return next;
      },
      { replace },
    );
  }
  const setPage = (p: number) => setQuery({ page: String(p) });

  const paged = kind === "pdf" || (kind === "docx" && !!model.data?.rendition);
  const pageCount = version?.extraction?.page_count ?? model.data?.run?.page_count ?? 0;
  const useList = uses.data ?? [];

  function openPassage(u: EvidenceUse) {
    setQuery({ anchor: String(u.anchor_id), ...(u.page_start ? { page: String(u.page_start) } : {}) }, false);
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

  const passages = (
    <PassagesList
      code={code}
      uses={useList}
      loading={uses.isPending && !!version}
      anchor={anchor}
      onSelect={openPassage}
      menu={(group) => evidenceUseItems(code, group, { navigate, message, onOpen: () => openPassage(group[0]) })}
      empty="No passage of this source is linked yet. Select text in the document to link one."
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
                    ocrPages={version?.extraction?.ocr_pages ?? []}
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
                  <FindInPages code={code} label={label} version={version.number} count={pageCount} page={page} onPage={setPage} />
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
      { anchor: String(c.anchor_id), ...(c.anchor.page_start ? { page: String(c.anchor.page_start) } : {}) },
      false,
    );
  }

  const linkedCount = new Set(useList.map((u) => u.target)).size;
  const rightTabs: PanelTab[] = [
    {
      key: "passage",
      label: "Passage",
      children: <PassageTab code={code} anchorId={anchor} uses={useList} defaultClaim={claim} />,
    },
    {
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
    },
    {
      key: "linked",
      label: (
        <span>
          Linked claims{linkedCount ? <span className="muted num"> {linkedCount}</span> : null}
        </span>
      ),
      children: (
        <LinkedClaimsTab
          code={code}
          uses={useList}
          loading={uses.isPending && !!version}
          anchorId={anchor}
          onSelect={openPassage}
        />
      ),
    },
    {
      key: "details",
      label: "Details",
      children: (
        <DetailsTab
          code={code}
          detail={detail.data}
          version={version}
          page={page}
          paged={paged}
          onVersion={(n) => setQuery({ v: String(n), page: "1", anchor: null }, false)}
        />
      ),
    },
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
      reveal={{ right: selectedCommentId ?? anchor }}
      left={{ label: "Pages and passages", tabs: leftTabs, activeTab: activeLeft, onTabChange: setLeftTab }}
      right={{ label: "Passage and details", tabs: rightTabs, activeTab: rightTab, onTabChange: setRightTab }}
    >
      <Toolbar>
        <Button
          size="small"
          type="text"
          icon={<LeftOutlined />}
          onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(`/c/${code}`))}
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
      </Toolbar>
      {!version ? (
        <Alert type="warning" showIcon banner title={`Version ${v} of ${label} is not available in ${code}.`} />
      ) : (
        <div
          ref={centre}
          style={{ flex: 1, minHeight: 0 }}
          {...selectionMenu.bind(() => selectionMenuItems(centre.current, message))}
        >
          <SourceViewer
            key={`${label}:${v}`}
            code={code}
            label={label}
            version={v}
            kind={version.kind}
            page={page}
            anchorId={anchor}
            onPageChange={setPage}
            defaultClaim={claim}
          />
          {selectionMenu.menu}
        </div>
      )}
    </Workspace>
  );
}
