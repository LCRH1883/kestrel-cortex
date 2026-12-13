import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { lazy, Suspense, useState } from "react";
import { api, fileUrl, type VersionSummary } from "@caseorg/api-client/api";
import { readingCopyName } from "./kinds";
import { previewMode } from "./previewMode";
import "./evidencePreview.css";

const PdfPreview = lazy(() => import("../inbox/InboxPdfAttachment"));

interface Props {
  code: string;
  label: string;
  version: VersionSummary | null | undefined;
  compact?: boolean;
}

const notes = {
  missing: "There is no file to preview.",
  offline: "Connect the evidence drive to preview this file.",
  chat: "Open in Chats to read the conversation.",
  unsupported: "No preview for this file type.",
  unavailable: "No reading is available for this version.",
  pending: "Preparing preview…",
};

/** Remount on selection changes so a previous file, page or error never follows the selection. */
export function EvidencePreview({ code, label, version, compact }: Props) {
  const key = [code, label, version?.number, version?.extraction?.id].join(":");
  return (
    <section className={compact ? "ev-preview ev-preview--compact" : "ev-preview"} aria-label="File preview" key={key}>
      <PreviewBody code={code} label={label} version={version} />
    </section>
  );
}

function PreviewBody({ code, label, version }: Props) {
  const mode = previewMode(version);
  if (!version) return <div role="status">{notes.missing}</div>;
  if (mode === "reading" || mode === "pdf") {
    const url = fileUrl(code, label, version.number, mode === "reading" ? "reading" : "original");
    return (
      <Suspense fallback={<div role="status">Loading PDF…</div>}>
        <PdfPreview key={url} passive file={url} />
        {mode === "reading" && <div className="ev-preview-note">{readingCopyName(version)}</div>}
      </Suspense>
    );
  }
  if (mode === "image") return <ImagePreview url={fileUrl(code, label, version.number)} name={version.original_name} />;
  if (mode === "sample") return <ReadingSample code={code} label={label} version={version} />;
  return <div role="status">{notes[mode]}</div>;
}

function ImagePreview({ url, name }: { url: string; name: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return <div role="status" className="muted">Image preview unavailable.{" "}
    <Button size="small" onClick={() => setFailed(false)}>Retry</Button>
  </div>;
  return <img src={url} alt={name} decoding="async" loading="lazy" onError={() => setFailed(true)} />;
}

interface Sample {
  sample: ({ type: string; text: string } | { row: string; cells: string[] })[];
  truncated: boolean;
  earlier: boolean;
}

function ReadingSample({ code, label, version }: { code: string; label: string; version: VersionSummary }) {
  const { number, extraction } = version;
  const result = useQuery({
    queryKey: ["reader-sample", code, label, number, extraction?.id, extraction?.status],
    queryFn: ({ signal }) => api<Sample>(
      `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/versions/${number}/reader?sample=1`,
      { signal },
    ),
    gcTime: 0,
    retry: false,
  });
  if (result.isPending) return <div role="status">Loading preview…</div>;
  if (result.isError) return (
    <div className="muted" role="status">Preview unavailable. <Button size="small" onClick={() => result.refetch()}>Retry</Button></div>
  );
  const { sample, truncated, earlier } = result.data;
  if (!sample?.length) return <div role="status" className="muted">No readable text to preview.</div>;
  return (
    <>
      <div className="ev-preview-content" tabIndex={0} role="region" aria-label="Reading excerpt">
        {"cells" in sample[0] ? (
          <table aria-label="Spreadsheet excerpt">
            <tbody>{sample.map((block, i) => "cells" in block && (
              <tr key={i}>
                <th scope="row">{block.row}</th>
                {block.cells.map((value, j) => <td key={j}>{value}</td>)}
              </tr>
            ))}</tbody>
          </table>
        ) : (
          <div className="ev-preview-text">
            {sample.map((block, i) => "text" in block && (
              block.type === "heading" ? <strong key={i}>{block.text}</strong> : <div key={i}>{block.text}</div>
            ))}
          </div>
        )}
      </div>
      {(earlier || truncated) && (
        <div className="ev-preview-note">{earlier && "Earlier reading. "}{truncated && "Showing an excerpt."}</div>
      )}
    </>
  );
}
