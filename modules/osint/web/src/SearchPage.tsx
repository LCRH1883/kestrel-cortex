import { countLabel } from "./countLabel";
import { Fragment } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { type ResultGroup, resultKinds, resultUrl, searchUrl } from "./explorerData";
import { InvestigationSearch } from "./InvestigationSearch";

function Match({ text, query }: { text: string; query: string }) {
  // Treat all characters literally and render source text as text nodes.
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return <>{text.split(new RegExp(`(${escaped})`, "ig")).map((part, i) =>
    i % 2 ? <mark key={i}>{part}</mark> : <Fragment key={i}>{part}</Fragment>)}</>;
}

export function Matches({ id, group, query, filtered }: { id: number; group: ResultGroup; query: string; filtered: boolean }) {
  const { kind, total, items, page, page_size } = group;
  const name = resultKinds[kind], pages = Math.ceil(total / page_size);
  return <section id={"results-" + id + "-" + kind} className="result-section" aria-label={name}>
    <div className="section-heading">
      <h2>{name} <span>{total.toLocaleString()}</span></h2>
      {!filtered && pages > 1 && <RefLink to={searchUrl(id, query, kind)}>View all {name.toLowerCase()}</RefLink>}
    </div>
    <ul className="explorer-results">{items.map(row => <li key={row.id}>
      <RefLink to={resultUrl(id, row)}><Match text={row.title} query={query} /></RefLink>
      {row.label && <div className="explorer-label"><Match text={row.label} query={query} /></div>}
      {row.context && <p><Match text={row.context} query={query} /></p>}
    </li>)}</ul>
    {group.unavailable > 0 && <p className="failure" role="status">
      {group.unavailable} {group.unavailable === 1 ? "match is" : "matches are"} hidden on this page because the original could not be verified.
    </p>}
    {filtered && pages > 1 && <nav aria-label="Search pages" className="compact-actions">
      {page > 1 && <RefLink to={searchUrl(id, query, kind, page - 1)}>Previous</RefLink>}
      <span>Page {page} of {pages.toLocaleString()}</span>
      {page < pages && <RefLink to={searchUrl(id, query, kind, page + 1)}>Next</RefLink>}
    </nav>}
  </section>;
}

export function SearchPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const query = params.get("q")?.trim() || "";
  const kind = params.get("kind") || "";
  const page = Number(params.get("page")) || 1;
  const across = params.get("scope") === "all";
  const workspace = useQuery({
    queryKey: ["investigations", "workspace-search", query, kind, page], gcTime: 0, enabled: across && !!query,
    refetchOnWindowFocus: "always",
    queryFn: ({ signal }) => {
      const args = new URLSearchParams({ q: query, page: String(page) });
      if (kind) args.set("kind", kind);
      return api<{ matches: { id: number; title: string; groups: ResultGroup[]; total: number }[];
        total: number; page: number; page_size: number }>("workspace-search?" + args, { signal });
    },
  });
  const batch = workspace.isSuccess && !workspace.isFetching ? workspace.data : undefined;
  const search = useQuery({
    queryKey: ["investigations", id, "search", query, kind, page], enabled: !!query && !across, gcTime: 0,
    queryFn: ({ signal }) => {
      const args = new URLSearchParams({ q: query, page: String(page) });
      if (kind) args.set("kind", kind);
      return api<{ total: number; groups: ResultGroup[] }>(`investigations/${id}/search?${args}`, { signal });
    },
  });
  return <div className="reading-width search-page">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>{across ? "Search all investigations" : "Search investigation"}</h1></header>
    <InvestigationSearch key={JSON.stringify([query, kind, page])} id={id} detailed across={across} query={query} kind={kind} />
    {!query && <p className="metadata">Find a name, phrase or identifier in local evidence, research and analysis. Search includes file text, machine transcripts and imported CSV cells.</p>}
    {query && <RefLink to={searchUrl(id, query, kind) + (across ? "" : "&scope=all")}>
      {across ? "Search this investigation only" : "Search all investigations"}</RefLink>}
    {query && across && <>
      {workspace.isFetching && <p role="status">Searching investigations…</p>}
      {workspace.isError && <Failure error={workspace.error} retry={() => void workspace.refetch()} />}
      {batch && <>
        <nav className="compact-actions" aria-label="Investigation batches">
          {batch.page > 1 && <RefLink to={searchUrl(id, query, kind, batch.page - 1) + "&scope=all"}>Previous</RefLink>}
          <span>Investigations {(batch.page - 1) * batch.page_size + 1}–{Math.min(batch.total, batch.page * batch.page_size)} of {batch.total}</span>
          {batch.page * batch.page_size < batch.total &&
            <RefLink to={searchUrl(id, query, kind, batch.page + 1) + "&scope=all"}>Next</RefLink>}
        </nav>
        {!batch.matches.length && <p role="status">No matches in this batch.</p>}
        {batch.matches.map(inv => <section key={inv.id}>
          <h2><RefLink to={searchUrl(inv.id, query, kind)}>{inv.title} · {countLabel(inv.total, "result")}</RefLink></h2>
          {inv.groups.map(group => <Matches key={group.kind} id={inv.id} query={query} group={group} filtered={false} />)}
        </section>)}
      </>}
    </>}
    {!across && <>
      {query && search.isPending && <p role="status">Searching this investigation…</p>}
      {query && search.isError && <Failure error={search.error} retry={() => void search.refetch()} />}
      {query && search.isSuccess && <>
        <div className="search-summary">
          <p role="status">{search.data.total.toLocaleString()} {search.data.total === 1 ? "result" : "results"} for “{query}”</p>
          {kind && <RefLink to={searchUrl(id, query)}>Search all records</RefLink>}
        </div>
        {!search.data.total && <Empty title="No matching records">Try a shorter phrase or a different spelling.</Empty>}
        <div className={search.data.groups.length > 3 ? "search-columns" : undefined}>
          {search.data.groups.length > 3 && <nav className="result-shortcuts" aria-label="Jump to results">
            {search.data.groups.map(group => <a key={group.kind} href={"#results-" + id + "-" + group.kind}>
              <span>{resultKinds[group.kind]}</span><strong>{group.total.toLocaleString()}</strong>
            </a>)}
          </nav>}
          <div>{search.data.groups.map(group =>
            <Matches key={group.kind} id={id} query={query} group={group} filtered={!!kind} />)}</div>
        </div>
      </>}
    </>}
  </div>;
}
