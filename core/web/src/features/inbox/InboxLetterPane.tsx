import { DownloadOutlined, ExportOutlined } from "@ant-design/icons";
import { Button, Skeleton } from "antd";
import { lazy, Suspense } from "react";
import { apiUrl } from "@caseorg/api-client/api";
import { bytes, kindLabel } from "../evidence/kinds";
import type { InboxRow } from "./types";
import "./inboxReadingPane.css";

const InboxPdfAttachment = lazy(() => import("./InboxPdfAttachment"));

const IMAGE = new Set(["image", "png", "jpeg", "jpg", "gif", "webp", "bmp"]);

/** A letter (PDF, scan, Word file…) in the correspondence inbox: read it before sorting it to a case. */
export function InboxLetterPane({ row }: { row: InboxRow }) {
  const url = apiUrl(`correspondence/inbox-messages/${row.id}/file`);
  const kind = (row.kind ?? "").toLowerCase();
  return (
    <section className="inbox-read" aria-label="Letter reading pane">
      <header className="inbox-read-header">
        <h2>{row.title || row.original_filename}</h2>
        <div className="muted" style={{ fontSize: 12 }}>
          <span className="mono">{row.label}</span> · {row.original_filename} · {bytes(row.size)} · {kindLabel(row.kind)}
        </div>
      </header>
      <div className="inbox-read-actions" style={{ display: "flex", gap: 8 }}>
        <Button size="small" icon={<ExportOutlined />} href={url} target="_blank" rel="noopener noreferrer">
          Open
        </Button>
        <Button size="small" icon={<DownloadOutlined />} href={`${url}?download=1`} download>
          Download
        </Button>
      </div>
      {kind === "pdf" ? (
        <Suspense fallback={<Skeleton active />}>
          <InboxPdfAttachment file={url} />
        </Suspense>
      ) : IMAGE.has(kind) ? (
        <img src={url} alt={row.title || row.original_filename} className="inbox-read-image" />
      ) : (
        <p className="muted">No preview for this file type here. Use Open or Download.</p>
      )}
    </section>
  );
}
