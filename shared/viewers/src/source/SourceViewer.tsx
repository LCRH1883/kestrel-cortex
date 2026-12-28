import { passageText } from "../pdf/cite";
import { DownloadOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Alert, Button, Skeleton } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { fileUrl } from "@caseorg/api-client/api";
import { PdfReader, type SelectionAction } from "../pdf/PdfReader";
import { getAnchor, sourceUses } from "../pdf/types";
import { TextSectionsViewer } from "./TextSectionsViewer";
import { ImageViewer } from "./ImageViewer";
import { SheetViewer } from "./SheetViewer";
import { MarkdownViewer } from "./MarkdownViewer";
import { MediaViewer } from "./MediaViewer";
import { OcrButton, OcrMenu } from "./OcrButton";
import { ProcessingState } from "./ProcessingState";
import { ReadOnlyContext, useReadOnly } from "./readOnly";
import { transcriptLines } from "./transcriptHref";
import { readerQuery } from "./types";
import { opensText, sectionMatch } from "./readerPins";
import "./source.css";

export interface SourceViewerProps {
  code: string;
  label: string;
  version: number;
  /** Version kind from the evidence detail (pdf, docx, html, markdown, image, ...). */
  kind: string;
  page: number;
  anchorId?: number;
  readingId?: number;
  readingLine?: number;
  readingPassage?: number;
  searchHit?: string;
  rowId?: number;
  cell?: string;
  onPageChange: (page: number) => void;
  defaultClaim?: string;
  /** Screen-specific action on a selected PDF passage (PDFs only). */
  selectionAction?: SelectionAction;
  /** Opens the screen's "Find in this document" from a paged source's toolbar. */
  onFind?: () => void;
  /** A new reading was explicitly published outside this viewer. */
  readingRevision?: number;
  /** Let the full reader switch its outline and pages together with the cited text. */
  sectionView?: { pdfFor?: number | string; selectPdf: (passage?: number | string) => void };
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
    case "ods":
      return "OpenDocument spreadsheet";
    case "odt":
      return "OpenDocument text";
    case "rtf":
      return "Rich Text";
    case "xlsx":
      return "Excel workbook";
    case "csv":
      return "CSV";
    case "image":
      return "image";
    case "audio":
      return "audio recording";
    case "video":
      return "video recording";
    case "other":
      return "original file";
    case "email":
      return `email fixed PDF page ${page}`;
    default:
      return undefined;
  }
}

/** Picks the reader for a version's kind. PDFs keep the existing PdfReader. */
export function SourceViewer(props: SourceViewerProps) {
  const { code, label, version: v, kind, page, anchorId, readingId, onPageChange, defaultClaim, selectionAction } = props;
  const paged = kind === "pdf";
  const [localPdf, selectLocalPdf] = useState<number | string>();
  const { pdfFor, selectPdf } = props.sectionView ?? { pdfFor: localPdf, selectPdf: selectLocalPdf };
  const readOnly = useReadOnly();
  const model = useQuery({
    ...readerQuery(code, label, v, kind, anchorId, props.rowId, readingId),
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
        readingId={readingId}
        readingLine={props.readingLine}
        onPageChange={onPageChange}
        defaultClaim={defaultClaim}
        rev={props.readingRevision == null ? rev : `${props.readingRevision}-${rev}`}
        selectionAction={selectionAction}
        latestRun={model.data?.latest_run}
        onFind={props.onFind}
        toolbarExtra={<OcrMenu code={code} label={label} version={v} run={model.data?.latest_run} />}
      />
    );
  }
  if (model.isPending) return <Skeleton active style={{ padding: 24 }} />;
  if (model.isError) return <Alert type="error" showIcon banner title={`Could not open this source: ${model.error.message}`} />;

  const m = model.data;
  const format = m.reader_kind ?? m.kind;
  const media = m.kind === "audio" || m.kind === "video";
  const state = m.historical || readOnly || media ? null
    : <ProcessingState code={code} label={label} version={v} run={m.latest_run} />;
  const common = { code, model: m, focus: focus.data, uses: uses.data, defaultClaim };
  const requestedHit = anchorId || readingId || props.rowId ? undefined : props.searchHit;
  const match = sectionMatch(m, requestedHit);
  const textProps = { ...common, focus: match ?? focus.data };
  const readingKey = `${code}:${label}:${v}:${m.run?.id}`;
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

  const linked = focus.data?.locator?.kind === "section" && (m.kind === "docx" || m.kind === "email")
    && focus.data.label === label && focus.data.version === v ? focus.data
    : m.kind === "docx" || m.kind === "email" ? match : undefined;
  const textOpen = opensText(m.kind, linked, pdfFor);
  const hint = linked?.locator.kind === "section" ? linked.locator.page_hint : null;
  const fixedPage = hint && hint > 0 && hint <= (m.run?.page_count ?? 0) ? hint : null;
  const sectionSwitch = linked && m.rendition && (
    <div className="src-note" role="note">
      <span>{match ? "Search result in the reading text" : textOpen ? "Cited text" : "The citation points to the reading text."}
        {fixedPage ? " · Approximate PDF page " + fixedPage : " · No PDF page recorded"}</span>
      <Button size="small" type="link" onClick={() => {
        selectPdf(textOpen ? linked.id : undefined);
        if (textOpen && fixedPage) onPageChange(fixedPage);
      }}>{textOpen ? "Show fixed PDF" : match ? "Show result" : "Show cited text"}</Button>
    </div>
  );

  let body;
  if (textOpen && (m.kind !== "email" || m.rendition)) {
    body = <TextSectionsViewer key={readingKey} {...textProps} />;
  } else if (m.kind === "docx") {
    const tracked = m.run?.details?.tracked_changes;
    const passage = readingId && props.readingPassage
      ? m.blocks.find((block) => block.id === props.readingPassage)
      : undefined;
    body = (
      <>
        {readingId && props.readingPassage && (passage
          ? <div className="src-note" role="note">
              <div><strong>Compared text from this reading</strong>
                <blockquote>{passage.text}</blockquote>
                {passage.page_hint == null && <small>No fixed PDF page was recorded for this passage.</small>}
              </div>
            </div>
          : <Alert type="warning" title="The linked passage is unavailable in this reading." />)}
        <div className="src-note" role="note">
          <span>
            {m.rendition ? "Fixed PDF rendering of the Word file. Page numbers and highlights refer to this frozen rendering"
              : "No fixed PDF rendering is available for this reading"}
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
              readingId={readingId}
              onPageChange={onPageChange}
              onFind={props.onFind}
              defaultClaim={defaultClaim}
              latestRun={null}
            />
          </div>
        ) : null}
      </>
    );
  } else if (m.kind === "email" && (m.rendition || m.blocks.length > 0)) {
    body = (
      <>
        <div className="src-note" role="note">
          {m.rendition ? <span>
            Fixed PDF reading copy of the email. Page numbers and highlights refer to this frozen rendering
            {m.run?.details?.rendering ? ` (${String(m.run.details.rendering.converter ?? "")})` : ""}.
          </span> : <span>No fixed PDF is available. Showing the saved email text.</span>}
          <Button
            size="small"
            type="link"
            icon={<DownloadOutlined />}
            href={`${fileUrl(code, label, v, "original")}&download=1`}
          >
            Original email
          </Button>
        </div>
        {m.rendition ? <div style={{ flex: 1, minHeight: 0 }}>
          <PdfReader
            key={`${label}:${v}:${m.rendition.id}`}
            code={code}
            label={label}
            version={v}
            page={page}
            anchorId={anchorId}
            onPageChange={onPageChange}
            defaultClaim={defaultClaim}
            latestRun={null}
          />
        </div> : (
          <ReadOnlyContext.Provider value>
            <TextSectionsViewer key={readingKey} {...textProps} />
          </ReadOnlyContext.Provider>
        )}
      </>
    );
  } else if (format === "html" || format === "rtf" || format === "odt") {
    body = <TextSectionsViewer key={readingKey} {...textProps} />;
  } else if (format === "xlsx" || format === "csv" || format === "ods") {
    body = <SheetViewer key={`${code}:${label}:${v}:${m.run?.id}:${!!m.historical}`}
      rowId={anchorId ? undefined : props.rowId} cell={anchorId ? undefined : props.cell} {...common} />;
  } else if (m.kind === "markdown") {
    body = <MarkdownViewer key={readingKey + (match?.id ?? "")} {...textProps} />;
  } else if (media) {
    body = <MediaViewer key={`${code}:${label}:${v}`} code={code} model={m} focus={focus.data} uses={uses.data} defaultClaim={defaultClaim} />;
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
  } else if (focus.data && transcriptLines(code, focus.data)) {
    const lines = transcriptLines(code, focus.data)!;
    body = (
      <div className="src-note" role="note">
        <div>
          <strong>{lines.where}</strong>
          <blockquote>{passageText(focus.data)}</blockquote>
          {!readOnly && <RefLink to={lines.href}>Open these lines in the transcript</RefLink>}
        </div>
      </div>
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
      {requestedHit && !match && <Alert type="warning" showIcon banner
        title="This search result no longer matches the current reading. Search again to locate the words." />}
      {(m.kind !== "docx" || textOpen) && focusNote}
      {sectionSwitch}
      <ReadOnlyContext.Provider value={readOnly || !!m.historical || !!readingId || (textOpen && m.kind === "email")}>
        <div style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>{body}</div>
      </ReadOnlyContext.Provider>
    </div>
  );
}
