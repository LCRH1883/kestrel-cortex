import { countLabel } from "./countLabel";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import type { Investigation } from "./data";
import { findingUrl } from "./reportData";
import { originalUrl } from "./evidenceData";
import { resultKinds, searchUrl, type ResultGroup } from "./explorerData";
import { Matches } from "./SearchPage";

type Batch = { total: number; page: number; page_size: number;
  matches: { id: number; title: string; total: number; groups: ResultGroup[] }[] };
type Observation = { finding?: number; title: string; label: string; investigation: number; sources: { file: number; anchor: number }[] };
type Review = { limited: boolean; groups: { reason: string; rows: Observation[] }[] };

function Across() {
  const [input, setInput] = useState("");
  const [kind, setKind] = useState("");
  const [term, setTerm] = useState("");
  const search = useQuery({
    queryKey: ["investigations", "home-search", term, kind], gcTime: 0, enabled: !!term,
    queryFn: async ({ signal }) => {
      const matches = new Map<number, Batch["matches"][number]>();
      for (let page = 1; ; page++) {
        const args = new URLSearchParams({ q: term, page: String(page) });
        if (kind) args.set("kind", kind);
        const batch = await api<Batch>("workspace-search?" + args, { signal });
        for (const item of batch.matches) matches.set(item.id, item);
        if (page * batch.page_size >= batch.total) break;
      }
      return Array.from(matches.values());
    },
  });
  return <>
    <form className="compact-actions" onSubmit={e => {
      e.preventDefault();
      if (input.trim() === term) void search.refetch(); else setTerm(input.trim());
    }}>
      <label>Search across investigations<input type="search" required maxLength={160} value={input}
        onChange={e => { setInput(e.target.value); setTerm(""); }} /></label>
      <label>Record type<select value={kind} onChange={e => setKind(e.target.value)}>
        <option value="">All records</option>
        {Object.entries(resultKinds).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <button disabled={!input.trim() || search.isFetching}>Search all</button>
    </form>
    {search.isFetching && <p role="status">Searching saved material…</p>}
    {search.isError && <Failure error={search.error} />}
    {search.isSuccess && !search.isFetching && search.data && <>
      <p role="status">{countLabel(search.data.length, "matching investigation")}</p>
      {search.data.map(inv => <details key={inv.id} className="provenance">
        <summary>{inv.title} · {countLabel(inv.total, "result")}</summary>
        <RefLink to={searchUrl(inv.id, term, kind)}>Open investigation results</RefLink>
        {inv.groups.map(group => <Matches key={group.kind} id={inv.id} group={group} query={term} filtered={false} />)}
      </details>)}
    </>}
  </>;
}

function Compare({ rows }: { rows: Investigation[] }) {
  const [first, setFirst] = useState(rows[0].id);
  const [other, setOther] = useState(0);
  const review = useQuery({
    queryKey: ["investigations", first, "review-claims", other], gcTime: 0,
    queryFn: ({ signal }) => api<Review>("investigations/" + first + "/review-claims" +
      (other ? "?other=" + other : ""), { signal }),
  });
  return <>
    <div className="compact-actions">
      <label>Investigation<select value={first} onChange={e => { setFirst(Number(e.target.value)); setOther(0); }}>
        {rows.map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
      </select></label>
      <label>Compare with<select value={other} onChange={e => setOther(Number(e.target.value))}>
        <option value={0}>Look for conflicts within this investigation</option>
        {rows.filter(r => r.id !== first).map(r => <option key={r.id} value={r.id}>{r.title}</option>)}
      </select></label>
    </div>
    <p>{other ? "Review shared names and identifiers before drawing conclusions. No records are merged." :
      "Different dates, statements or attributes may reflect changing circumstances. Check both sources."}</p>
    {review.isFetching && <p role="status">Verifying citations…</p>}
    {review.isError && <Failure error={review.error} />}
    {review.isSuccess && !review.isFetching && review.data && <>
      <p role="status">{countLabel(review.data.groups.length, other ? "possible connection" : "possible conflict")}
        {review.data.limited && " · Limited to the first 500 records per type."}</p>
      {review.data.groups.map((group, i) => <section className="text-section" key={i}>
        <h3>{group.reason}</h3>
        <ul>{group.rows.map((row, j) => <li key={j}>{row.title} · {row.label}{" "}
          {row.finding && <RefLink to={findingUrl(row.investigation, row.finding)}>Full finding </RefLink>}
          {row.sources.map(s => <RefLink key={s.anchor} to={originalUrl(row.investigation, s.file, s.anchor)}>
            Citation #{s.anchor}{" "}</RefLink>)}</li>)}</ul>
      </section>)}
    </>}
  </>;
}

export function WorkspaceTools({ rows }: { rows: Investigation[] }) {
  const [open, setOpen] = useState(false);
  return <>
    <Across />
    <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>Compare investigations and check for contradictions</summary>
      {open && <Compare rows={rows} />}
    </details>
  </>;
}
