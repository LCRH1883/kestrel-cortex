import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { archiveTime, type CaptureResponse, type Comparison } from "./archiveComparisonData";
import { Failure } from "./controls";
import { originalsKey, originalsPath } from "./evidenceData";
import { ArchiveReportChange } from "./ArchiveReportChange";

function PassageChange({ before, after }: { before: string; after: string }) {
  const tokens = (text: string) => text.match(/\s+|[\p{L}\p{M}\p{N}_]+|[^\s\p{L}\p{M}\p{N}_]/gu) ?? [];
  const left = tokens(before), right = tokens(after);
  let start = 0, end = 0;
  const length = Math.min(left.length, right.length);
  while (start < length && left[start] === right[start]) start++;
  while (end < length - start && left[left.length - end - 1] === right[right.length - end - 1]) end++;
  const prefix = left.slice(0, start).join(""), suffix = left.slice(left.length - end).join("");
  return <li className="passage-change">
    {before && <div className="passage-before"><strong>Before</strong><p>{prefix}<del>{left.slice(start, left.length - end).join("")}</del>{suffix}</p></div>}
    {after && <div className="passage-after"><strong>After</strong><p>{prefix}<ins>{right.slice(start, right.length - end).join("")}</ins>{suffix}</p></div>}
  </li>;
}

function ResponseDescription({ side, item }: { side: string; item: CaptureResponse | null }) {
  if (!item) return <div><dt>{side}</dt><dd>No observed reference</dd></div>;
  return <div><dt>{side}</dt><dd>
    <span>{item.state === "missing" ? "Missing from archive" : item.state === "unavailable" ? "Response unavailable" : "Captured"}
      {item.status !== null && ` · HTTP ${item.status}`}{item.content_type && " · " + item.content_type}</span>
    {item.at && <time dateTime={item.at} title={item.at}>{archiveTime(item.at)}</time>}
    {item.url && <span className="capture-address">{item.url}</span>}
    {item.sha256 && <code title="Response body SHA-256">SHA-256 · {item.sha256}</code>}
  </dd></div>;
}

export function ReadableChanges({ text }: { text: Comparison["text"] }) {
  return <section className="text-section"><h2>Readable text</h2>
    {text.partial && <p className="capture-limit">Only the available text was compared.</p>}
    {text.status === "unavailable" && <p>A readable comparison is unavailable for this pair.</p>}
    {text.status === "unchanged" && <p>No differences in the compared text.</p>}
    {text.changes.length > 0 && <ol className="passage-changes" aria-label="Text changes">
      {text.changes.map((change, i) => <PassageChange key={i} {...change} />)}</ol>}
    {text.omitted > 0 && <p>{text.omitted} additional text changes exceed the display limit.</p>}
  </section>;
}

function resourceChangeLabel(before: CaptureResponse | null, after: CaptureResponse | null) {
  if (!before) return "Reference added";
  if (!after) return "Reference removed";
  if (before.state !== after.state) {
    if (after.state === "missing") return "Missing in comparison";
    if (after.state === "unavailable") return "Unavailable in comparison";
    return before.state === "missing" ? "Previously missing" : "Previously unavailable";
  }
  if (before.status !== after.status) return "HTTP status changed";
  if (before.sha256 !== after.sha256) return "Resource content changed";
  return "Resource changed";
}

function ReferenceChanges({ resources, links }: Pick<Comparison, "resources" | "links">) {
  return <>
    <section className="text-section"><h2>Referenced resources</h2>
      {!resources.complete && <p className="capture-limit">Resource coverage is incomplete for these captures.</p>}
      {resources.changes.length ? <ul className="archive-resource-list">{resources.changes.map(change =>
        <li key={change.url}><details><summary>
          <strong>{resourceChangeLabel(change.before, change.after)}</strong>
          {" · "}{change.url}</summary>
          <dl className="capture-response-pair"><ResponseDescription side="Baseline" item={change.before} />
            <ResponseDescription side="Comparison" item={change.after} /></dl></details></li>)}</ul> :
        <p>{resources.complete ? "No changes to the observed resources." : "No confirmed resource changes."}</p>}
      {resources.omitted > 0 && <p>{resources.omitted} additional resource changes exceed the display limit.</p>}
    </section>
    <section className="text-section"><h2>Link destinations</h2>
      {!links.complete && <p className="capture-limit">Link coverage is incomplete for these captures.</p>}
      {links.removed.length + links.added.length ? <ul className="archive-link-changes">
        {links.removed.map(url => <li key={"removed:" + url}><strong>Removed</strong> · {url}</li>)}
        {links.added.map(url => <li key={"added:" + url}><strong>Added</strong> · {url}</li>)}
      </ul> : <p>{links.complete ? "No changes to the observed link destinations." : "No confirmed link changes."}</p>}
      {links.omitted > 0 && <p>{links.omitted} additional link changes exceed the display limit.</p>}
    </section>
  </>;
}

function CaptureLimits({ data }: { data: Comparison }) {
  return <section className="text-section"><h2>Capture limitations</h2>
    {(["before", "after"] as const).map(side => {
      const notes = data.limitations[side];
      return notes.length > 0 && <div key={side}><strong>{side === "before" ? "Baseline" : "Comparison"}</strong>
        <ul>{notes.map((note, i) => <li key={i}>{note}</li>)}</ul></div>;
    })}
  </section>;
}

export function useChangePicker() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const picker = params.get("report_change");
  // Keep reviewed keys through focus rechecks without putting a batch of hashes in the URL.
  // A link from the single-change picker can still open its original selection.
  const stored = location.state?.archiveChangeKeys;
  const selected: string[] = picker === "select" ? (Array.isArray(stored) ? stored : []) : picker ? [picker] : [];
  function choose(keys: string[] | null) {
    const next = new URLSearchParams(params);
    const state = { ...location.state };
    if (keys) {
      next.set("report_change", "select");
      state.archiveChangeKeys = keys;
    } else {
      next.delete("report_change");
      delete state.archiveChangeKeys;
    }
    setParams(next, { replace: true, preventScrollReset: true, state });
  }
  return { picker, selected, choose };
}

export function ArchiveChanges({ id, left, page, right, otherPage, children }: {
  id: number; left: number; page: number; right: number; otherPage: number; children?: ReactNode;
}) {
  const { picker, selected, choose } = useChangePicker();
  const result = useQuery({
    queryKey: [...originalsKey(id), left, "wacz", "compare", page, right, otherPage],
    queryFn: ({ signal }) => api<Comparison>(`${originalsPath(id)}/${left}/wacz/pages/${page}/compare?other_original=${right}&other_page=${otherPage}`, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0,
  });
  if (result.isError) return <Failure error={result.error} retry={() => void result.refetch()} />;
  if (!result.data || result.isFetching) return <p role="status">Comparing preserved captures…</p>;
  const data = result.data;
  return <section aria-label="Capture changes" className="archive-changes">
    {data.report_changes.length > 0 && <button type="button" className="primary" onClick={() => choose(
      data.report_changes.length === 1 ? [data.report_changes[0].key] : []
    )}>Add changes to report</button>}
    {picker && <ArchiveReportChange key={`${left}-${page}-${right}-${otherPage}`} id={id} data={data}
      selected={selected} choose={choose} refresh={() => void result.refetch()} />}
    <p className="archive-payload">{data.payload.changed === null ? "Response body comparison unavailable" :
      data.payload.changed ? "Captured response body changed" : "Captured response body unchanged"}</p>
    <details className="archive-response-details"><summary>Response and file fingerprints</summary>
      <dl className="capture-response-pair"><ResponseDescription side="Baseline response" item={data.payload.before} />
        <ResponseDescription side="Comparison response" item={data.payload.after} />
        <div><dt>Baseline WACZ · {data.left.filename} · v{data.left.version}</dt><dd><code>SHA-256 · {data.left.sha256}</code></dd></div>
        <div><dt>Comparison WACZ · {data.right.filename} · v{data.right.version}</dt><dd><code>SHA-256 · {data.right.sha256}</code></dd></div>
      </dl>
    </details>
    <ReadableChanges text={data.text} />
    <ReferenceChanges resources={data.resources} links={data.links} />
    {(data.limitations.before.length > 0 || data.limitations.after.length > 0) && <CaptureLimits data={data} />}
    {children}
  </section>;
}
