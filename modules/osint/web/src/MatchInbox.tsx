import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CheckOutlined, RightOutlined } from "@caseorg/ui/icons";
import { Empty, Failure } from "./controls";
import { displayDate } from "./data";
import { PageButtons } from "./PageButtons";
import { MatchReview, useDecide } from "./MatchReview";
import { countMatches, evidenceUrl, localDay, matchStates, reviewKey, reviewPath, type Match, type MatchFilter,
  type MatchPage, type ReviewOverview } from "./reviewData";

function InboxList({ id, rows, refresh, open }: {
  id: number; rows: Match[]; refresh: () => void; open: (rows: Match[]) => void;
}) {
  const [checked, setChecked] = useState<Map<number, number>>(new Map());
  const [notice, setNotice] = useState("");
  const today = localDay();
  const selected = rows.filter(row => checked.get(row.id) === row.revision);
  function saved(count: number) {
    setChecked(new Map());
    setNotice(count === 1 ? "Review saved." : `${count} reviews saved.`);
  }
  const decision = useDecide(id, saved);
  function select(row: Match) {
    setNotice("");
    setChecked(previous => {
      const next = new Map(previous);
      if (previous.get(row.id) === row.revision) next.delete(row.id);
      else next.set(row.id, row.revision);
      return next;
    });
  }
  return <>
    <div className="inbox-bulk">
      <label className="check-line"><input type="checkbox" checked={selected.length === rows.length} disabled={decision.isPending}
        onChange={event => { setNotice(""); setChecked(event.target.checked ? new Map(rows.map(row => [row.id, row.revision])) : new Map()); }} />
        {selected.length ? `${selected.length} selected` : "Select page"}</label>
      {selected.length > 0 && <div className="compact-actions">
        {(["reviewed", "following", "dismissed", "new"] as const).map(state =>
          <button className="secondary" key={state} disabled={decision.isPending}
            onClick={() => decision.mutate({ rows: selected, state })}>
            {{ reviewed: "Mark reviewed", following: "Follow up", dismissed: "Dismiss", new: "Return to New" }[state]}
          </button>)}
      </div>}
      {notice && <span className="muted" role="status"><CheckOutlined /> {notice}</span>}
    </div>
    {decision.isError && <Failure error={decision.error} retry={() => { decision.reset(); setChecked(new Map()); refresh(); }} />}
    <ul className="match-list">{rows.map((row, index) => <li key={row.id}>
      <input type="checkbox" aria-label={`Select ${row.title}${row.record ? " record " + row.record : ""}`}
        checked={checked.get(row.id) === row.revision} onChange={() => select(row)} disabled={decision.isPending} />
      <div className="match-summary">
        <button type="button" className="open-match" disabled={decision.isPending} onClick={() => { setNotice(""); open(rows.slice(index)); }}>
          <strong>{row.title}</strong>{row.record && <span> · Record {row.record}</span>}
          <RightOutlined />
        </button>
        {row.record && <p className="match-record">{row.record_label ?? "This edition could not be verified."}</p>}
        <div className="muted">{row.name} · {row.edition ? row.edition + " · " : ""}Version {row.version}
          {row.page && ` · Page ${row.page}`}{row.visual_page && " · OCR page " + row.visual_page}
          {row.transcript_line && " · Machine transcript"} · {displayDate(row.imported_at)}</div>
        {row.note && <p className="match-note">{row.note}</p>}
      </div>
      <div className="match-meta">
        <span className={row.state === "new" || (row.follow_up_on && row.follow_up_on <= today) ? "match-due" : "muted"}>
          {matchStates[row.state]}{row.follow_up_on && " · " + row.follow_up_on}
        </span>
        <RefLink to={evidenceUrl(id, row)}>Open original</RefLink>
      </div>
    </li>)}</ul>
  </>;
}

export function MatchInbox({ id, overview }: { id: number; overview: ReviewOverview }) {
  const [params, setParams] = useSearchParams();
  // Hold the current page order while each decision moves an item out of the filtered list.
  const [review, setReview] = useState<Match[]>([]);
  const filter = params.get("state") || "new";
  const state = Object.hasOwn(matchStates, filter) ? filter as MatchFilter : "new";
  const search = params.get("search") || "";
  const selected = overview.searches.find(row => String(row.id) === search);
  const counts = selected?.counts ?? overview.counts;
  const page = Math.max(1, Number(params.get("page")) || 1);
  const key = new URLSearchParams({ state, ...(search ? { search } : {}), page: String(page) }).toString();
  const list = useQuery({
    queryKey: [...reviewKey(id), "matches", key, countMatches(counts), countMatches(counts, state)],
    gcTime: 0,
    queryFn: ({ signal }) => api<MatchPage>(`${reviewPath(id)}/matches?${key}`, { signal }),
    enabled: !!overview.searches.length && (!search || !!selected),
  });
  function choose(nextState: string, nextSearch = search, nextPage = 1) {
    setParams({ state: nextState, ...(nextSearch ? { search: nextSearch } : {}), ...(nextPage > 1 ? { page: String(nextPage) } : {}) });
  }
  if (!overview.searches.length) return <Empty title="No saved searches yet">Save a local search to flag matching files and records as you import them.</Empty>;
  if (search && !selected) return <div className="empty"><h3>Search unavailable</h3>
    <button className="secondary" onClick={() => choose("new", "")}>Show all searches</button></div>;
  return <>
    <div className="review-filters">
      <label>Saved search<select value={search} onChange={e => choose(state, e.target.value)}>
        <option value="">All saved searches</option>
        {overview.searches.map(row => <option key={row.id} value={row.id}>{row.name}{!row.active ? " · paused" : ""}</option>)}
      </select></label>
      <label>Show<select value={state} onChange={e => choose(e.target.value)}>
        {(Object.keys(matchStates) as MatchFilter[]).map(key => <option key={key} value={key}>
          {matchStates[key]} ({countMatches(counts, key).toLocaleString()})</option>)}
      </select></label>
    </div>
    {selected && <p className="metadata preserve">“{selected.query}” · {selected.target === "originals" ? "Original files" :
      selected.single_series ? selected.dataset_title || "One dataset" : "Public records"}{!selected.active && " · Paused"}</p>}
    {state !== "following" && overview.due > 0 && <button className="secondary due-shortcut" onClick={() => choose("following", "")}>
      {overview.due} {overview.due === 1 ? "follow-up" : "follow-ups"} due</button>}
    {list.isPending && <p role="status">Loading matches…</p>}
    {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
    {list.isSuccess && (list.data.matches.length ? <>
      <InboxList key={key} id={id} rows={list.data.matches} open={setReview} refresh={() => void list.refetch()} />
      <PageButtons page={list.data.page} total={list.data.total} size={list.data.page_size} label="Alert" onChange={value => choose(state, search, value)} />
    </> : <Empty title={state === "new" ? "No new matches" : "No matches in this view"}>
      {state === "new" ? "New imports will be checked against your active searches." :
        state === "all" ? "This search will also check future imports." : "Choose another status or saved search."}
    </Empty>)}
    {review.length > 0 && <MatchReview key={review[0].id} id={id} hit={review[0]} close={() => setReview([])}
      next={review.length > 1 ? () => setReview(current => current.slice(1)) : undefined} />}
  </>;
}
