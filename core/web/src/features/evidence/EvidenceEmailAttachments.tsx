import { Button } from "antd";
import { lazy, Suspense, useState } from "react";
import { apiUrl } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { EmailDetail } from "./evidenceEmail";
import { fileTag } from "./kinds";
import "./evidencePreview.css";

const PdfPreview = lazy(() => import("../inbox/InboxPdfAttachment"));
type Props = Pick<EmailDetail, "label" | "version" | "attachments"> & { code: string };

export function EvidenceEmailAttachments({ code, label, version, attachments }: Props) {
  const [open, setOpen] = useState("");
  if (!attachments.length) return null;
  const base = `proceedings/${encodeURIComponent(code)}/evidence-emails/${encodeURIComponent(label)}/${version}/preview`;
  return <PanelSection title="Attachments" count={attachments.length}>
    <ul className="ev-mail-parts">
      {attachments.map(file => {
        const name = file.filename || file.media_type || "Attachment";
        const url = apiUrl(`${base}?part=${encodeURIComponent(file.path)}`);
        const pdf = file.media_type === "application/pdf" || /\.pdf$/i.test(name);
        const image = /^image\/(png|jpeg|gif|webp|bmp)$/i.test(file.media_type) || /\.(png|jpe?g|gif|webp|bmp)$/i.test(name);
        return <li key={url}>
          <span className="file-tag">{fileTag(name, "file")}</span>
          <span className="ev-mail-part">{name}
            {file.label && <RefLink className="id" to={evidenceUrl(code, file.label)}>{file.label}</RefLink>}</span>
          {(pdf || image) && <Button type="text" size="small" aria-expanded={open === url}
            onClick={() => setOpen(open === url ? "" : url)}>
            {open === url ? "Close preview" : "Preview"}
          </Button>}
          {open === url && <div className="ev-preview">
            {pdf ? <Suspense fallback={<div role="status">Loading PDF…</div>}>
              <PdfPreview passive file={url} />
            </Suspense> : <ImagePreview url={url} name={name} />}
          </div>}
        </li>;
      })}
    </ul>
  </PanelSection>;
}

function ImagePreview({ url, name }: { url: string; name: string }) {
  const [failed, setFailed] = useState(false);
  return failed ? <div role="status">Image preview unavailable.</div>
    : <img src={url} alt={name} decoding="async" onError={() => setFailed(true)} />;
}
