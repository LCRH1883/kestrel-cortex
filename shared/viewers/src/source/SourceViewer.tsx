import { DownloadOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Skeleton } from "antd";
import { fileUrl } from "@caseorg/api-client/api";
import { PdfReader, type SelectionAction } from "../pdf/PdfReader";
import { getAnchor, sourceUses } from "../pdf/types";
import { HtmlViewer } from "./HtmlViewer";
import { ImageViewer } from "./ImageViewer";
import { MarkdownViewer } from "./MarkdownViewer";
import { OcrButton } from "./OcrButton";
import { ProcessingState } from "./ProcessingState";
import { readerModel } from "./types";
import "./source.css";

export interface SourceViewerProps {
  code: string;
  label: string;
  version: number;
  /** Version kind from the evidence detail (pdf, docx, html, markdown, image, ...). */
  kind: string;
  page: number;
  anchorId?: number;
  onPageChange: (page: number) => void;
  defaultClaim?: string;
  /** Screen-specific action on a selected PDF passage (PDFs only). */
  selectionAction?: SelectionAction;
}

/** "Where am I" text for SourceHeader, by kind. */
export function viewerWhere(kind: string | undefined, page: number): string | undefined {
  switch (kind) {
    case "docx":
      return `fixed PDF page ${page}`;
    case "html":
      return "HTML (sanitized preview)";
    case "markdown":
      return "Markdown";
    case "image":
      return "image";
    case "email":
      return `email fixed PDF page ${page}`;
    default:
      return undefined;
  }
}

/** Picks the reader for a version's kind. PDFs keep the existing PdfReader. */
export function SourceViewer(props: SourceViewerProps) {
  const { code, label, version: v, kind, page, anchorId, onPageChange, defaultClaim, selectionAction } = props;
  const paged = kind === "pdf";
  const model = useQuery({
    queryKey: ["reader", code, label, v],
    queryFn: () => readerModel(code, label, v),
    refetchInterval: (q) => {
      const s = q.state.data?.latest_run?.status;
      return s === "pending" || s === "running" ? 4000 : false;
    },
  });
  // When a run started here (e.g. Run OCR) finishes, reload the page text and the reading copy.
  const qc = useQueryClient();
  const [rev, setRev] = useState(0);
  const lastStatus = useRef<string | undefined>(undefined);
  const latestStatus = model.data?.latest_run?.status;
  useEffect(() => {
    const was = lastStatus.current;
    lastStatus.current = latestStatus;
    if ((was === "pending" || was === "running") && latestStatus && latestStatus !== was) {
      qc.invalidateQueries({ queryKey: ["pageText", code, label, v] });
      qc.invalidateQueries({ queryKey: ["evidence", code, label] });
      setRev((n) => n + 1);
    }
  }, [latestStatus, qc, code, label, v]);
  const focus = useQuery({
    queryKey: ["anchor", code, anchorId],
    queryFn: () => getAnchor(code, anchorId!),
    enabled: !!anchorId && !paged,
  });
  const uses = useQuery({
    queryKey: ["uses", code, label, v],
    queryFn: () => sourceUses(code, label, v),
    enabled: !paged,
  });

  if (paged) {
    return (
      <PdfReader
        key={`${label}:${v}`}
        code={code}
        label={label}
        version={v}
        page={page}
        anchorId={anchorId}
        onPageChange={onPageChange}
        defaultClaim={defaultClaim}
        rev={rev}
        selectionAction={selectionAction}
        toolbarExtra={<OcrButton code={code} label={label} version={v} run={model.data?.latest_run} />}
      />
    );
  }
  if (model.isPending) return <Skeleton active style={{ padding: 24 }} />;
  if (model.isError) return <Alert type="error" showIcon banner title={`Could not open this source: ${model.error.message}`} />;

  const m = model.data;
  const state = <ProcessingState code={code} label={label} version={v} run={m.latest_run} />;
  const common = { code, model: m, focus: focus.data, uses: uses.data, defaultClaim };
  const focusNote =
    focus.isError ? (
      <Alert type="error" showIcon banner title="The linked passage is not available in this proceeding." />
    ) : focus.data?.alignment?.status === "unresolved" ? (
      <Alert
        type="warning"
        showIcon
        banner
        title={`Unresolved passage: ${focus.data.alignment.reason} Quote: “${focus.data.quote}”`}
      />
    ) : null;

  let body;
  if (m.kind === "docx") {
    const tracked = m.run?.details?.tracked_changes;
    body = (
      <>
        <div className="src-note" role="note">
          <span>
            Fixed PDF rendering of the Word file. Page numbers and highlights refer to this frozen rendering
            {m.run?.details?.rendering ? ` (${String(m.run.details.rendering.converter ?? "")})` : ""}.
            {tracked?.rendered_as_markup &&
              " The Word file has tracked changes: the rendering shows them as markup (deleted text struck through); search uses the accepted text."}
          </span>
          <Button
            size="small"
            type="link"
            icon={<DownloadOutlined />}
            href={`${fileUrl(code, label, v, "original")}&download=1`}
          >
            Original .docx
          </Button>
        </div>
        {m.rendition ? (
          <div style={{ flex: 1, minHeight: 0 }}>
            <PdfReader
              key={`${label}:${v}:${m.rendition.id}`}
              code={code}
              label={label}
              version={v}
              page={page}
              anchorId={anchorId}
              onPageChange={onPageChange}
              defaultClaim={defaultClaim}
            />
          </div>
        ) : null}
      </>
    );
  } else if (m.kind === "email" && m.rendition) {
    body = (
      <>
        <div className="src-note" role="note">
          <span>
            Fixed PDF reading copy of the email. Page numbers and highlights refer to this frozen rendering
            {m.run?.details?.rendering ? ` (${String(m.run.details.rendering.converter ?? "")})` : ""}.
          </span>
          <Button
            size="small"
            type="link"
            icon={<DownloadOutlined />}
            href={`${fileUrl(code, label, v, "original")}&download=1`}
          >
            Original email
          </Button>
        </div>
        <div style={{ flex: 1, minHeight: 0 }}>
          <PdfReader
            key={`${label}:${v}:${m.rendition.id}`}
            code={code}
            label={label}
            version={v}
            page={page}
            anchorId={anchorId}
            onPageChange={onPageChange}
            defaultClaim={defaultClaim}
          />
        </div>
      </>
    );
  } else if (m.kind === "html") {
    body = <HtmlViewer {...common} />;
  } else if (m.kind === "markdown") {
    body = <MarkdownViewer {...common} />;
  } else if (m.kind === "image") {
    body = (
      <>
        <div className="src-note" role="note">
          <span>Captured image with OCR text.</span>
          <OcrButton code={code} label={label} version={v} run={m.latest_run} />
        </div>
        <ImageViewer key={rev} {...common} />
      </>
    );
  } else {
    body = (
      <div className="src-note" role="note">
        <span>In-app reading is not available for this kind of file ({m.kind_help}).</span>
        <Button size="small" type="link" icon={<DownloadOutlined />} href={`${fileUrl(code, label, v, "original")}&download=1`}>
          Original
        </Button>
      </div>
    );
  }
  return (
    <div style={{ height: "100%", display: "flex", flexDirection: "column", minHeight: 0 }}>
      {state}
      {m.kind !== "docx" && focusNote}
      <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>{body}</div>
    </div>
  );
}
