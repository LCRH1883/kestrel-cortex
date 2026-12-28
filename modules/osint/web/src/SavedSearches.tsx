import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiDelete } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { countMatches, matchUrl, reviewKey, reviewPath, type SavedSearch } from "./reviewData";

function SearchRow({ id, row }: { id: number; row: SavedSearch }) {
  const [dialog, setDialog] = useState<"rename" | "remove">();
  const cache = useQueryClient();
  const path = `${reviewPath(id)}/searches/${row.id}`;
  const change = useMutation({
    mutationFn: (fields: { name: string } | { active: boolean } | "remove") =>
      fields === "remove" ? apiDelete(path) : submit<void>(path, "PATCH", fields),
    onSuccess: async () => {
      setDialog(undefined);
      await cache.invalidateQueries({ queryKey: reviewKey(id) });
    },
  });
  const close = () => { setDialog(undefined); change.reset(); };
  const total = countMatches(row.counts);
  const target = row.target === "originals" ? "Original files" :
    row.single_series ? (row.dataset_title || "One dataset") + " · Related editions" : "All public records";
  return <li>
    <div className="section-heading">
      <h2><RefLink to={matchUrl(id, row.id)}>{row.name}</RefLink></h2>
      <span className={row.active ? "watch-active" : "muted"}>{row.active ? "Active" : "Paused"}</span>
    </div>
    <p>“{row.query}” <span className="muted">· {target}</span></p>
    <div className="compact-actions">
      <RefLink to={matchUrl(id, row.id)}>{total.toLocaleString()} {total === 1 ? "match" : "matches"}</RefLink>
      {!!row.counts.new && <RefLink to={matchUrl(id, row.id, "new")}>{row.counts.new.toLocaleString()} new</RefLink>}
      {!!row.counts.following && <RefLink to={matchUrl(id, row.id, "following")}>{row.counts.following.toLocaleString()} to follow up</RefLink>}
      <span className="row-meta">{row.checked_at && "Last checked " + new Date(row.checked_at).toLocaleString()}</span>
    </div>
    <div className="compact-actions">
      <button className="secondary" disabled={change.isPending} onClick={() => change.mutate({ active: !row.active })}>
        {row.active ? "Pause" : "Resume"}</button>
      <button className="quiet" disabled={change.isPending} onClick={() => setDialog("rename")}>Rename</button>
      <button className="quiet" disabled={change.isPending} onClick={() => setDialog("remove")}>Remove</button>
    </div>
    {!row.active && <p className="muted">Resuming will check imports made while this search was paused.</p>}
    {change.isError && !dialog && <Failure error={change.error} />}
    {dialog === "rename" && <Dialog title="Rename saved search" close={close} busy={change.isPending}>
      <form onSubmit={e => { e.preventDefault(); change.mutate({ name: String(new FormData(e.currentTarget).get("name")) }); }}>
        <label>Search name<input required autoFocus name="name" maxLength={100} defaultValue={row.name} /></label>
        {change.isError && <Failure error={change.error} />}
        <FormActions action="Rename" close={close} busy={change.isPending} />
      </form>
    </Dialog>}
    {dialog === "remove" && <Dialog title="Remove saved search?" close={close} busy={change.isPending}>
      <p className="preserve">Removing “{row.name}” deletes its matches, review notes and reminders. Your original evidence, citations and findings stay in place.</p>
      {change.isError && <Failure error={change.error} />}
      <div className="form-actions"><button className="secondary" disabled={change.isPending} onClick={close}>Cancel</button>
        <button className="danger" disabled={change.isPending} onClick={() => change.mutate("remove")}>Remove search</button></div>
    </Dialog>}
  </li>;
}

export function SavedSearches({ id, searches }: { id: number; searches: SavedSearch[] }) {
  if (!searches.length) return <Empty title="No saved searches">Save a phrase or identifier to follow new imports in this investigation.</Empty>;
  return <><p className="metadata">Active searches check the evidence you import into this investigation.</p>
    <ul className="review-list">{searches.map(row => <SearchRow key={row.id} id={id} row={row} />)}</ul></>;
}
