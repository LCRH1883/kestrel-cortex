import { Alert, Button, Skeleton } from "antd";
import { Link } from "react-router-dom";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import "./research.css";
import { researchError } from "./types";
import { useSettings, useDocument, SavedLink, ExternalLink } from "./researchParts";

/** Split the text into paragraphs on line breaks (chunks are joined first so a split line stays whole). */
function paragraphs(text: string) {
  return text
    .split(/\n+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function Reader({ code, citation, reader }: { code: string; citation: string; reader: ReturnType<typeof useDocument> }) {
  if (reader.isPending)
    return (
      <div className="rs-block">
        <p className="muted">
          Reading {citation} from A2AJ…
        </p>
        <Skeleton active paragraph={{ rows: 8 }} />
      </div>
    );
  if (!reader.data)
    return (
      <div className="rs-pad">
        <Alert type="error" showIcon title={`Could not open ${citation}`} description={researchError(reader.error)} />
      </div>
    );
  const pages = reader.data.pages;
  const d = pages[0];
  const last = pages[pages.length - 1];
  const text = pages.map((x) => x.text).join("");
  return (
    <article className="rs-reader" aria-label={`${d.name}, ${d.citation}`}>
      <header className="rs-doc-head">
        <div className="rs-doc-name">{d.name}</div>
        <div className="mono">{[d.citation, d.citation2].filter(Boolean).join(" · ")}</div>
        <div className="muted">
          {d.court}
          {d.date && (
            <>
              {" · "}Decided {formatDate(d.date)}
            </>
          )}
          {d.citing_cases_count != null && (
            <>
              {" · "}Cited by <span className="num">{d.citing_cases_count}</span>
            </>
          )}
        </div>
        <div className="rs-doc-links">
          {d.url && <ExternalLink href={d.url}>Official source</ExternalLink>}
          {d.canlii_url && <ExternalLink href={d.canlii_url}>Open on CanLII</ExternalLink>}
          {d.existing && <SavedLink code={code} existing={d.existing} />}
        </div>
      </header>
      <p className="warn-line rs-banner">
        <span className="dot m-warn" aria-hidden />
        <span>
          <strong>Unofficial copy</strong> via A2AJ. Check the official source before relying on it.
        </span>
      </p>
      <div className="rs-text">
        {paragraphs(text).map((t, i) => (
          <p key={i}>{t}</p>
        ))}
      </div>
      <div className="rs-more">
        {last.has_more ? (
          <>
            <Button size="small" loading={reader.isFetchingNextPage} onClick={() => reader.fetchNextPage()}>
              Load more
            </Button>
            <span className="muted">
              Showing the first <span className="num">{last.end.toLocaleString()}</span> characters.
            </span>
          </>
        ) : (
          <span className="muted">End of the text.</span>
        )}
        {reader.isFetchNextPageError && <span className="rs-error">Could not load more: {researchError(reader.error)}</span>}
      </div>
      {d.upstream_license && (
        <details className="rs-licence">
          <summary>Licence and source terms</summary>
          <p>{d.upstream_license}</p>
        </details>
      )}
    </article>
  );
}

/** The research reader for one citation, for use outside the research view (e.g. an AI suggestion's "Open text"). */
export function ResearchReader({ code, citation }: { code: string; citation: string }) {
  const settings = useSettings();
  const enabled = !!settings.data?.a2aj_enabled;
  const reader = useDocument(code, citation, enabled);
  if (settings.isPending) return <p className="u5-hint rs-pad">Loading…</p>;
  if (!enabled)
    return (
      <p className="u5-hint rs-pad">
        Case-law search is off, so the text can't be read here. Turn it on in <Link to="?view=research">Find case law</Link>, or
        use the CanLII or official links above.
      </p>
    );
  return <Reader code={code} citation={citation} reader={reader} />;
}

// ---------------------------------------------------------------- right: Save
