import { Tooltip } from "antd";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import type { LinkStatus, SourceLink } from "./draftsApi";

const STATUS: Record<LinkStatus, { text: string; tone: "ok" | "warn" | "neutral"; hint: string }> = {
  "source-linked": { text: "Verbatim", tone: "ok", hint: "The quotation is still word-for-word in the note." },
  "source-linked, edited": {
    text: "Edited",
    tone: "warn",
    hint: "The note's text no longer matches the original quotation shown below.",
  },
  "source-linked, not used": {
    text: "Not used now",
    tone: "neutral",
    hint: "The quotation is not in the note now. The source stays linked, and so do its limits on sharing.",
  },
  "source unavailable": {
    text: "Unavailable",
    tone: "neutral",
    hint: "This source is not available in this proceeding (for example, its permission was revoked).",
  },
};

/** Right panel "Sources" tab: each linked passage, and whether the note still quotes it verbatim. */
export function SourcesPanel({ code, links }: { code: string; links: SourceLink[] }) {
  if (links.length === 0) {
    return <p className="muted u4-pad">No linked sources. Notes made from a source passage list it here.</p>;
  }
  return (
    <ol className="u4-sources" aria-label="Linked sources">
      {links.map((l) => {
        const s = STATUS[l.status];
        const sourceUrl = l.open_url || (l.label ? readerUrl(code, l.label, l.version, l.page_start, { anchor: l.anchor_id }) : null);
        return (
          <li key={l.id}>
            <div className="u4-src-head">
              {l.available ? (
                <>
                  {sourceUrl ? (
                    <RefLink to={sourceUrl} title="Open this passage in the reader">
                      <span className="mono">
                        {l.label} v{l.version}
                      </span>
                    </RefLink>
                  ) : (
                    <span className="mono">
                      {l.label} v{l.version}
                    </span>
                  )}
                  {l.page_label &&
                    (sourceUrl ? (
                      <RefLink to={sourceUrl} title="Open this passage in the reader">
                        <span className="mono muted">{l.page_label}</span>
                      </RefLink>
                    ) : (
                      <span className="mono muted">{l.page_label}</span>
                    ))}
                  {l.origin === "ocr" && <span className="muted">OCR text</span>}
                </>
              ) : (
                <span className="muted">Source {l.position}</span>
              )}
              <Tooltip title={s.hint}>
                <span className="u4-status" tabIndex={0} aria-label={`${s.text}: ${s.hint}`}>
                  <StatusChip tone={s.tone}>{s.text}</StatusChip>
                </span>
              </Tooltip>
            </div>
            {l.available && (
              <>
                {l.title && (
                  <div className="muted u4-src-title">
                    {l.label ? (
                      <RefLink to={evidenceUrl(code, l.label)} title="Open the evidence details">
                        {l.title}
                      </RefLink>
                    ) : (
                      l.title
                    )}
                  </div>
                )}
                {l.original_quote && <blockquote className="quote u4-quote">{l.original_quote}</blockquote>}
                {l.open_url && (
                  <Link to={l.open_url} aria-label={`Open source ${l.label} ${l.page_label ?? ""}`}>
                    Open source
                  </Link>
                )}
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}
