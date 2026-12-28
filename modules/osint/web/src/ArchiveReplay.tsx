import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { originalUrl, originalsKey, originalsPath } from "./evidenceData";
import type { ArchivePage } from "./importData";
import { archiveTime, captureLabel, compareUrl, useArchiveManifest } from "./archiveComparisonData";

interface Replay {
  page: ArchivePage;
  html: string;
  links: { page: number; url: string; title: string }[];
  missing: string[];
  limitations: string[];
  status: "available" | "partial" | "unavailable";
  response_at: string | null;
}

function ArchivedPage({ id, original, number }: { id: number; original: number; number: number }) {
  const replay = useQuery({
    queryKey: [...originalsKey(id), original, "wacz", "page", number],
    queryFn: ({ signal }) => api<Replay>(`${originalsPath(id)}/${original}/wacz/pages/${number}`, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0,
  });
  if (replay.isError) return <Failure error={replay.error} retry={() => void replay.refetch()} />;
  if (!replay.data || replay.isFetching) return <p role="status">Reading the archived page…</p>;
  const { status, page, html, links, missing, limitations, response_at } = replay.data;
  return <div className="archive-page">
    <p className="capture-address">{page.url}</p>
    <p className="metadata"><time dateTime={page.captured_at} title={page.captured_at}>{archiveTime(page.captured_at)}</time>
      {" · "}{status === "unavailable" ? "Page unavailable" : status === "partial" ? "Partial replay" : "Archived capture"}</p>
    {page.inferred && <p className="metadata">This page was found in the recorded web responses.</p>}
    {response_at && <p className="metadata">Recorded response · <time dateTime={response_at}>{response_at}</time></p>}
    {missing.length > 0 && <details className="provenance" open><summary>Missing resources ({missing.length})</summary>
      <ul>{missing.map((address, i) => <li key={i}>{address}</li>)}</ul></details>}
    {limitations.length > 0 && <details className="provenance" open={status === "unavailable"}><summary>Replay limitations</summary>
      <ul>{limitations.map((note, i) => <li key={i}>{note}</li>)}</ul></details>}
    {status !== "unavailable" && <iframe className="capture-replay" title="Archived page" sandbox="" referrerPolicy="no-referrer" srcDoc={html} />}
    {links.length > 0 && <nav aria-label="Archived links"><h3>Links in this capture</h3><ul>
      {links.map((link, i) => <li key={i}><RefLink to={originalUrl(id, original) + "&page=" + link.page}>{link.title || link.url}</RefLink></li>)}
    </ul></nav>}
  </div>;
}

export function ArchiveReplay({ id, original, citationPage }: { id: number; original: number; citationPage?: number | null }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const base = originalUrl(id, original);
  const manifest = useArchiveManifest(id, original);
  const data = manifest.isSuccess && !manifest.isFetching ? manifest.data : undefined;
  const raw = params.get("page");
  const number = citationPage ?? (raw === null ? data?.pages[0]?.number : /^[1-9]\d*$/.test(raw) ? Number(raw) : null);
  const selected = data?.pages.find(p => p.number === number);
  return <section className="text-section archive-replay" aria-label="Offline replay"><h2>Offline replay</h2>
    {manifest.isError ? <Failure error={manifest.error} retry={() => void manifest.refetch()} /> :
      !data ? <p role="status">Opening archive…</p> : <>
        <p className="metadata">WACZ {data.version} · {data.page_count} {data.page_count === 1 ? "page" : "pages"} · {data.response_count} archived responses</p>
        {data.omitted_page_count > 0 && <p className="capture-limit">{data.omitted_page_count} additional captures exceed the replay page limit.</p>}
        {data.pages.length ? <><label>Captured page<select aria-label="Captured page" value={selected?.number ?? ""}
          onChange={e => navigate(base + "&page=" + e.target.value)}>
          {!selected && <option value="" disabled>Choose a page</option>}
          {data.pages.map(page => <option value={page.number} key={page.number}>{captureLabel(page)}</option>)}
        </select></label>
          {selected ? <><RefLink className="button-link" to={compareUrl(id, original, selected.number)}>Compare captures</RefLink>
            <ArchivedPage key={selected.number} id={id} original={original} number={selected.number} /></> :
            <p role="status">This page is outside the archive. <RefLink to={base}>Open the first capture</RefLink></p>}</> :
          <p>The archive contains no replayable page entries. Its resources are preserved in the original download.</p>}
      </>}
  </section>;
}
