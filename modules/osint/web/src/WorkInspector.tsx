import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { ArrowLeftOutlined, CheckOutlined, EditOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CitedOriginals } from "./CitedOriginals";
import { Failure } from "./controls";
import { displayDate, investigationUrl, submit } from "./data";
import {
  isClosed, workKey, workKinds, workPath, workPriorities, workStatuses, type WorkDetail,
} from "./workData";
import { WorkEditor } from "./WorkEditor";
import { WorkSchedule } from "./WorkSchedule";

export function WorkInspector({ id, item, back, today }: { id: number; item: number; back: string; today: string }) {
  const cache = useQueryClient();
  const path = workPath(id) + "/" + item;
  const key = [...workKey(id), "detail", item];
  const query = useQuery({
    queryKey: key, queryFn: ({ signal }) => api<WorkDetail>(path, { signal }),
    gcTime: 0, refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  // Keep the revision the analyst opened, even if another window edits the item.
  const [editing, setEditing] = useState<WorkDetail | null>(null);
  const change = useMutation({
    mutationFn: (fields: object) => submit<WorkDetail>(path, "PATCH", fields),
    onSuccess: updated => {
      cache.setQueryData(key, updated);
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
    },
    onError: () => { void query.refetch(); },
  });
  const row = query.isSuccess ? query.data : undefined;
  const backLink = <RefLink to={back} className="work-return"><ArrowLeftOutlined /> Tasks &amp; leads</RefLink>;
  if (query.isError) return <>{backLink}<Failure error={query.error} retry={() => void query.refetch()} /></>;
  if (!row || (query.isFetching && !editing)) return <>{backLink}<p role="status">Opening item…</p></>;

  const apply = (fields: object) => change.mutate({ revision: row.revision, ...fields });
  return <article className="work-inspector">
    {backLink}
    <p className="work-meta">{workKinds[row.kind]} · {workStatuses[row.status]} · {workPriorities[row.priority]} priority</p>
    <h2>{row.title}</h2>
    {row.research_id && <p className="parent-reference">
      <RefLink to={investigationUrl(id, "research") + "?item=" + row.research_id}>Open journal entry</RefLink>
      {" · Created from revision "}{row.research_revision}
    </p>}
    <WorkSchedule row={row} today={today} />
    <fieldset className="plain-fields compact-actions" disabled={change.isPending || query.isFetching}>
      <button type="button" className="secondary" onClick={() => { change.reset(); setEditing(row); }}><EditOutlined /> Edit</button>
      {isClosed(row.status)
        ? <button type="button" className="secondary" onClick={() => apply({ status: "open" })}>Reopen</button>
        : <>
          {row.kind === "lead" && <button type="button" className="secondary" onClick={() => apply({ kind: "task" })}>Convert to task</button>}
          {row.status !== "in_progress" &&
            <button type="button" className="secondary" onClick={() => apply({ status: "in_progress" })}>Start work</button>}
          <button type="button" className="primary" onClick={() => apply({ status: "done" })}><CheckOutlined /> Mark done</button>
          <button type="button" className="quiet" onClick={() => apply({ status: "dismissed" })}>Dismiss</button>
        </>}
    </fieldset>
    {change.isError && <Failure error={change.error} />}
    <p className="metadata">Created {displayDate(row.created_at)}
      {row.converted_at && ` · Converted from lead ${displayDate(row.converted_at)}`}
      {row.closed_at ? ` · Closed ${displayDate(row.closed_at)}` : ` · Updated ${displayDate(row.updated_at)}`}
    </p>
    {row.next_step && <section className="text-section"><h2>Next step</h2><p>{row.next_step}</p></section>}
    {row.notes && <section className="text-section"><h2>Notes</h2><p>{row.notes}</p></section>}
    {row.citations.length ? <CitedOriginals id={id} citations={row.citations} /> :
      <section className="text-section"><h2>Original evidence</h2>
        <p className="muted">Edit this {row.kind} to link a saved citation.</p></section>}
    {editing && <WorkEditor id={id} kind={editing.kind} item={editing} checking={query.isFetching}
      close={() => { setEditing(null); void query.refetch(); }}
      saved={updated => { cache.setQueryData(key, updated); setEditing(null); }} />}
  </article>;
}
