import { WarningOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import type { SearchResponse } from "./searchApi";
import { kindLabel } from "./searchWords";

/** Operator fields the search API adds (search.operators); optional so older responses still type-check. */
type OperatorFields = { notice?: string | null; ignored_operators?: string[] };

/** How the words were read, what could not be searched, and the files whose text is not searched yet. */
export function SearchNotices({ data, code }: { data: SearchResponse; code: string }) {
  const [open, setOpen] = useState(false);
  const c = data.coverage;
  const errors = data.provider_errors ?? [];
  const notice = (data as SearchResponse & OperatorFields).notice;
  const gaps = c.processing + c.failed + c.not_searchable > 0;
  if (!notice && !errors.length && !data.resolver?.message && !gaps) return null;
  return (
    <div className="srch-notices">
      {notice && <p role="status">{notice}</p>}
      {data.resolver?.message && (
        <p>
          {data.resolver.message}
          {data.resolver.interpretation && ` Numbers here are read as: ${data.resolver.interpretation}.`}
        </p>
      )}
      {errors.length > 0 && (
        <div className="srch-notice" role="alert">
          <WarningOutlined aria-hidden />
          <span className="srch-notice-text">Some types could not be searched just now: {errors.map(kindLabel).join(", ")}.</span>
        </div>
      )}
      {gaps && (
        <div className="srch-notice">
          <WarningOutlined aria-hidden />
          <span className="srch-notice-text">{gapText(c)}</span>
          {(c.processing > 0 || c.failed > 0) && (
            <Button type="link" size="small" aria-expanded={open} onClick={() => setOpen(!open)}>
              {open ? "Hide them" : "Show them"}
            </Button>
          )}
          {open && (
            <div className="srch-gaps">
              {c.processing > 0 && <p>Still being read: <Labels code={code} labels={c.processing_labels} /></p>}
              {c.failed > 0 && (
                <p>
                  Could not be read: <Labels code={code} labels={c.failed_labels} />{" "}
                  <Link className="ref-link" to={`/c/${code}/evidence`}>Open evidence to retry</Link>
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** "19 files are still being read, so they are not searched yet. 2 could not be read." */
function gapText(c: SearchResponse["coverage"]): string {
  const files = (n: number) => `${n} file${n === 1 ? "" : "s"}`;
  return [
    c.processing > 0 &&
      `${files(c.processing)} ${c.processing === 1 ? "is still being read, so it is" : "are still being read, so they are"} not searched yet.`,
    c.failed > 0 && `${c.processing > 0 ? c.failed : files(c.failed)} could not be read${c.processing > 0 ? "" : `, so ${c.failed === 1 ? "its" : "their"} text is not searched`}.`,
    c.not_searchable > 0 && `${files(c.not_searchable)} ${c.not_searchable === 1 ? "is" : "are"} found by label and title only.`,
  ].filter(Boolean).join(" ");
}

/** Evidence labels, each a link to its details, separated by ", ". */
function Labels({ code, labels }: { code: string; labels: string[] }) {
  return labels.map((l, i) => (
    <span key={`${l}-${i}`}>
      {i > 0 && ", "}
      <RefLink to={evidenceUrl(code, l)} title="Open the details">{l}</RefLink>
    </span>
  ));
}
