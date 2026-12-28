import type { FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { BookOutlined, HistoryOutlined, PlusOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { displayDate, investigationUrl, type Investigation } from "./data";
import {
  bookmarkUrl, directoryCounts, directoryDetail, directoryFilters, directoryUrl,
  type DirectoryBookmark, type DirectoryCapture, type DirectoryGroup, type DirectoryPage,
} from "./directoryData";
import { fileSize, originalUrl } from "./evidenceData";
import { PageButtons } from "./PageButtons";
import { EvidenceTabs } from "./SectionTabs";
import { reliabilityLabels } from "./sourceReviewData";
import "./sourceDirectory.css";

const kinds = { file: "Original file", dataset: "Public records", browser: "Browser capture", wacz: "Web archive" };
const headings = {
  publisher: "Publisher", website: "Website", unknown: "Other sources", series: "Version history", bookmark: "Bookmark history",
};
const time = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
type View = { id: number; params: URLSearchParams };

function DirectorySearch({ id, params }: View) {
  const navigate = useNavigate();
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const next = new URLSearchParams();
    const query = String(form.get("q") || "").trim();
    const filter = String(form.get("filter") || "all");
    if (query) next.set("q", query);
    if (filter !== "all") next.set("filter", filter);
    if (form.get("by") === "website") next.set("by", "website");
    navigate(directoryUrl(id, next));
  }
  return <form className="directory-search" role="search" aria-label="Source directory" onSubmit={apply}
    onChange={e => { if (e.target instanceof HTMLSelectElement) e.currentTarget.requestSubmit(); }}>
    <label>Search sources<input name="q" type="search" defaultValue={params.get("q") ?? ""} maxLength={160}
      placeholder="Publisher, website, title or filename" autoComplete="off" /></label>
    <label>Group by<select name="by" defaultValue={params.get("by") ?? "publisher"}>
      <option value="publisher">Publisher</option><option value="website">Website</option>
    </select></label>
    <label>Show<select name="filter" defaultValue={params.get("filter") ?? "all"}>
      <option value="all">All records</option>
      {Object.entries(directoryCounts).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      {(["high", "medium", "low"] as const).map(key =>
        <option key={key} value={key}>{reliabilityLabels[key]} reliability</option>)}
    </select></label>
    <button className="secondary"><SearchOutlined /> Search</button>
  </form>;
}

function DirectoryTotals({ id, params, counts }: View & { counts: DirectoryPage["counts"] }) {
  return <nav className="directory-counts" aria-label="Source counts">
    {Object.entries(directoryCounts).map(([key, label]) => {
      const next = new URLSearchParams(params);
      const active = next.get("filter") === key;
      if (active) next.delete("filter"); else next.set("filter", key);
      next.delete("page");
      return <RefLink key={key} className={active ? "is-current" : undefined} to={directoryUrl(id, next)}>
        <strong>{counts[key as keyof typeof counts].toLocaleString()}</strong> {label}
      </RefLink>;
    })}
  </nav>;
}

function Bookmark({ id, params, item }: View & { item: DirectoryBookmark }) {
  const captures = item.capture_count;
  return <li>
    <div className="directory-primary">
      <RefLink to={bookmarkUrl(id, item.id)}>{item.title}</RefLink>
      <span className="directory-kind"><BookOutlined /> Bookmark · {displayDate(item.at)}</span>
    </div>
    {item.url && <p className="directory-address">{item.url}</p>}
    <div className="directory-actions">
      {captures ? <RefLink to={directoryDetail(id, params, { bookmark: String(item.id), filter: "captures" })}>
        {captures} linked {captures === 1 ? "capture" : "captures"}
      </RefLink> : <span>No linked capture</span>}
      <RefLink to={investigationUrl(id, "evidence") + "?import=1&reference=" + item.id}>Save original file</RefLink>
    </div>
  </li>;
}

function Receipt({ item }: { item: DirectoryCapture }) {
  const { receipt, assessment } = item;
  return <details className="directory-receipt">
    <summary>Capture details</summary>
    <dl>
      {item.publisher && <><dt>Publisher</dt><dd>{item.publisher}</dd></>}
      {item.url && <><dt>Source URL</dt><dd>{item.url}</dd></>}
      <dt>Captured</dt><dd><time dateTime={item.at}>{time.format(new Date(item.at))}</time></dd>
      {receipt.published_at && <><dt>Published</dt><dd>{time.format(new Date(receipt.published_at))}</dd></>}
      {receipt.observed_at && <><dt>Observed</dt><dd>{time.format(new Date(receipt.observed_at))}</dd></>}
      <dt>Original</dt><dd>#{item.id} · {item.filename} · {fileSize(receipt.size)}</dd>
      <dt>SHA-256</dt><dd><code>{receipt.sha256}</code></dd>
      <dt>Report citations</dt><dd>{receipt.report_allowed ? "Allowed" : "Restricted"}</dd>
      {receipt.limitations && <><dt>Limitations</dt><dd className="preserve">{receipt.limitations}</dd></>}
      {assessment.updated_at && <><dt>Assessed</dt><dd>{displayDate(assessment.updated_at)}
        {assessment.assessed_by && " · " + assessment.assessed_by}</dd></>}
      {assessment.rationale && <><dt>Private rationale</dt><dd className="preserve">{assessment.rationale}</dd></>}
      {assessment.origin && <><dt>Common origin</dt><dd>{assessment.origin}</dd></>}
    </dl>
  </details>;
}

function Capture({ id, params, item }: View & { item: DirectoryCapture }) {
  return <li>
    <div className="directory-primary">
      <RefLink to={originalUrl(id, item.id)}>{item.title} · Version {item.version}</RefLink>
      <span className="directory-kind">Reliability · <strong>{reliabilityLabels[item.rating]}</strong></span>
    </div>
    <p className="directory-address">{kinds[item.kind]} · {item.filename} · {displayDate(item.at)}</p>
    <div className="directory-actions">
      {item.version_count > 1 && !params.has("series") && <RefLink to={directoryDetail(id, params, { series: item.series })}>
        <HistoryOutlined /> Version history ({item.version_count})
      </RefLink>}
      {item.bookmark_id && <RefLink to={bookmarkUrl(id, item.bookmark_id)}>Bookmark · {item.bookmark_title}</RefLink>}
    </div>
    <Receipt item={item} />
  </li>;
}

function SourceGroup({ id, params, group, detail }: View & { group: DirectoryGroup; detail: boolean }) {
  const { captures, bookmarks } = group.counts;
  return <section className="directory-group" aria-label={group.label}>
    <div className="directory-heading">
      <div><span className="row-meta">{headings[group.basis]}</span><h2>{group.label}</h2></div>
      <div className="directory-summary">
        {captures > 0 && <span>{captures} {captures === 1 ? "capture" : "captures"}</span>}
        {bookmarks > 0 && <span>{bookmarks} {bookmarks === 1 ? "bookmark" : "bookmarks"}</span>}
      </div>
    </div>
    <ul>{group.items.map(item => item.type === "capture"
      ? <Capture key={"c" + item.id} id={id} params={params} item={item} />
      : <Bookmark key={"b" + item.id} id={id} params={params} item={item} />)}</ul>
    {!detail && captures + bookmarks > group.items.length &&
      <RefLink className="directory-history" to={directoryDetail(id, params, { group: group.key })}>
        View full source history
      </RefLink>}
  </section>;
}

export function SourceDirectory({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const params = directoryFilters(search);
  const detail = params.has("group") || params.has("bookmark") || params.has("series");
  const query = params.toString();
  const directory = useQuery({
    queryKey: ["investigations", id, "sources", query], gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: ({ signal }) => api<DirectoryPage>(`investigations/${id}/sources${query ? "?" + query : ""}`, { signal }),
  });
  function changePage(page: number) {
    const next = new URLSearchParams(params);
    next.set("page", String(page));
    navigate(directoryUrl(id, next));
  }
  const data = directory.isSuccess && !directory.isFetching ? directory.data : undefined;
  return <div className="reading-width source-directory">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Source directory</h1>
      <RefLink className="button-link" to={investigationUrl(id, "evidence") + "?view=references&new=1"}>
        <PlusOutlined /> Add bookmark
      </RefLink>
    </header>
    <EvidenceTabs id={id} sources />
    {detail ? <p className="metadata"><RefLink to={directoryDetail(id, params)}>All source groups</RefLink></p> :
      <>
        <DirectorySearch key={query} id={id} params={params} />
        <div className="directory-help">
          <p>Bookmarks are evidence references. Only files saved to a bookmark count as linked captures.</p>
          {query && <RefLink to={directoryUrl(id)}>Reset filters</RefLink>}
        </div>
        {data && <DirectoryTotals id={id} params={params} counts={data.counts} />}
      </>}
    {directory.isError ? <Failure error={directory.error} retry={() => void directory.refetch()} /> :
      !data ? <p role="status">Opening source directory…</p> :
      !data.total ? <Empty title={query ? "No matching sources" : "No sources yet"}>
        {query ? "Try changing the filters or returning to all sources." :
          <>Add a bookmark or <RefLink to={investigationUrl(id, "evidence") + "?import=1"}>save an original file</RefLink>.</>}
      </Empty> :
      <>
        {data.groups.map(group => <SourceGroup key={group.key} id={id} params={params} group={group} detail={detail} />)}
        <PageButtons page={data.page} size={data.page_size} total={data.total} onChange={changePage}
          label={detail ? "Source history" : "Source directory"} />
      </>}
  </div>;
}
