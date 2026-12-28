import { useLayoutEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CitedOriginals } from "./CitedOriginals";
import { Failure } from "./controls";
import { displayDate } from "./data";
import { entityUrl, type Entity } from "./entityData";
import { EntityProfileEditor, RetractAttribute } from "./EntityProfileEditor";
import { PageButtons } from "./PageButtons";
import { attributeUrl, loadAttributes, type EntityAttribute } from "./profileData";
import { confidenceLabels } from "./relationshipGraphData";
import "./entityProfile.css";

interface ProfileProps {
  id: number; entityId: number; members: Entity[]; selected: number; page: number;
}

type Action = { kind: "add"; seed?: EntityAttribute } | { kind: "edit" | "retract"; row: EntityAttribute };

export function EntityProfile({ id, entityId, members, selected, page }: ProfileProps) {
  const [action, setAction] = useState<Action | null>(null);
  const current = useRef<HTMLLIElement>(null);
  const revealed = useRef(false);
  const navigate = useNavigate();
  const cache = useQueryClient();
  const profile = useQuery({
    queryKey: ["investigations", id, "entities", entityId, "attributes", { selected, page }],
    queryFn: ({ signal }) => loadAttributes(id, entityId, selected, page, signal),
    refetchOnMount: "always", refetchOnWindowFocus: "always", gcTime: 0,
  });
  useLayoutEffect(() => {
    if (!selected || !current.current || revealed.current || profile.isFetching) return;
    revealed.current = true;
    current.current.focus({ preventScroll: true });
    current.current.scrollIntoView({ block: "nearest" });
  }, [selected, profile.isFetching]);

  const base = entityUrl(id, entityId);
  const pageUrl = (number: number) => base + (number > 1 ? "&attributePage=" + number : "");
  const close = () => setAction(null);
  const refresh = () => void cache.invalidateQueries({ queryKey: ["investigations", id] });
  function onError(error: Error) {
    if (error instanceof ApiError && [404, 409].includes(error.status)) refresh();
  }
  function saved(row: EntityAttribute) {
    close();
    navigate(attributeUrl(id, row.entity_id, row.id), { replace: action?.kind === "edit" });
    refresh();
  }
  const data = profile.isSuccess ? profile.data : undefined;
  const attributes = data?.attributes ?? [];
  const seed = action?.kind === "add" ? action.seed : undefined;
  const editing = action?.kind === "edit" ? action.row : undefined;
  return <section className="text-section entity-profile" aria-label="Profile attributes">
    <div className="section-heading"><h2>Profile attributes{data?.total ? ` (${data.total})` : ""}</h2>
      {data && <button type="button" className="secondary" onClick={() => setAction({ kind: "add" })}>Add attribute</button>}
    </div>
    {profile.isPending && <p role="status">Checking profile evidence…</p>}
    {profile.isError && <>
      <Failure error={profile.error} retry={() => void profile.refetch()} />
      {!!selected && <RefLink to={base}>Return to profile</RefLink>}
    </>}
    {data && !data.total && <p className="muted">Record an address, affiliation, date or identifier with a citation to the original file.</p>}
    {data && data.total > 0 && <>
      <ul className="profile-attributes">{attributes.map(row => {
        const active = row.id === selected;
        return <li key={row.id} aria-current={active || undefined} ref={active ? current : undefined} tabIndex={active ? -1 : undefined}>
          <RefLink className="attribute-summary" to={active ? pageUrl(data.page) : attributeUrl(id, entityId, row.id)}
            title={active ? "Close attribute evidence" : "Open attribute evidence"}>
            <span className="attribute-name">{row.name}{row.multiple_values && <span>Different values recorded</span>}</span>
            <span className="attribute-value">{row.value}</span>
            <span className="attribute-meta">Confidence · {confidenceLabels[row.confidence]}
              <span>{row.citations.length} {row.citations.length === 1 ? "citation" : "citations"} · Record #{row.entity_id}</span>
            </span>
          </RefLink>
          {active && <div className="attribute-detail">
            <p className="metadata">Origin · <RefLink to={entityUrl(id, row.entity_id)}>{row.entity_label} · #{row.entity_id}</RefLink>
              {" · Updated "}<time dateTime={row.updated_at}>{displayDate(row.updated_at)}</time></p>
            {row.note && <p>{row.note}</p>}
            <CitedOriginals id={id} citations={row.citations} />
            <div className="compact-actions">
              <button className="secondary" onClick={() => setAction({ kind: "edit", row })}>Edit attribute</button>
              <button className="secondary" onClick={() => setAction({ kind: "add", seed: row })}>Add another value</button>
              <button className="quiet" onClick={() => setAction({ kind: "retract", row })}>Retract attribute</button>
              <RefLink to={pageUrl(data.page)}>Close evidence</RefLink>
            </div>
          </div>}
        </li>;
      })}</ul>
      <PageButtons page={data.page} total={data.total} size={data.page_size} label="Profile attributes"
        onChange={number => navigate(pageUrl(number))} />
    </>}
    {action && data && (action.kind === "retract"
      ? <RetractAttribute id={id} row={action.row} close={close} onError={onError}
          retracted={() => { close(); navigate(pageUrl(data.page), { replace: true }); refresh(); }} />
      : <EntityProfileEditor id={id} members={members} origin={seed?.entity_id ?? entityId} initialName={seed?.name}
          names={attributes.map(row => row.name)} existing={editing} close={close} saved={saved} onError={onError} />)}
  </section>;
}
