import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { AccountMark, MarkHelp } from "@caseorg/core-web/features/chronology/AccountMark";
import { markWords, NOTHING_RECORDED } from "@caseorg/core-web/features/chronology/accountMarkWords";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { copyLinkItem, useMenuKit } from "../../claims/menuKit";
import type { DisputeState, ReviewStatus } from "../api";
import { incidentApi } from "../incidents/api";
import { ReviewState } from "../map/ReviewState";
import { eventDate, saidOn, SourceLink, speaker, type Account, type Source } from "./accounts";
import { BECAUSE, chainRows, pairCount, type ChainPair } from "./chainRows";
import "@caseorg/core-web/features/chronology/viewBar.css";
import "../../claims/claims.css";
import "../analysis.css";
import "./comparisons.css";

type Relation = {
  id: number; target_id: number; target: string; kind: string;
  proponent: string; review: string; dispute: string; sources: Source[];
};
type Chain = {
  event_id: number; event: string; date: string; role: string; role_key: string;
  accounts: Account[]; relations: Relation[];
};
/** The server sends the words of the state here, not its code. */
const DISPUTE: Record<string, DisputeState> = { Disputed: "disputed", "Not disputed": "undisputed", "Not yet known": "unknown" };

const anchorsOf = (data?: Chain[]) => new Set((data ?? []).flatMap((row) => [
  ...row.accounts.map((a) => a.source?.anchor_id),
  ...row.relations.flatMap((r) => r.sources.map((s) => s.anchor_id)),
]).filter((id) => id !== undefined));

/**
 * An incident's events with who said what and the page it rests on, beside its competing accounts or another incident.
 * Two events share a row only when something recorded joins them; the marks between say what differs.
 * URL: /c/:code/analysis/incidents/:localId/compare?against=INC-2
 */
export function IncidentSourceChainsPage() {
  const { code = "", localId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const kit = useMenuKit();
  const other = params.get("against");
  const incidents = useQuery({ queryKey: ["incident-list", code], queryFn: () => incidentApi.list(code) });
  const left = useChain(code, localId);
  const right = useChain(code, other);
  const pairs = useQuery({
    queryKey: ["incident", code, localId, "source-chain-rows", other ?? ""],
    queryFn: () => api<ChainPair[]>(`proceedings/${code}/analysis/incidents/${encodeURIComponent(localId)}/source-chain/rows${other ? `?against=${encodeURIComponent(other)}` : ""}`),
  });
  const isCompeting = (row: Chain) => row.role_key === "competing";
  const main = other ? left.data : left.data?.filter((row) => !isCompeting(row));
  const competing = other ? right : { ...left, data: left.data?.filter(isCompeting) };
  const [mine, theirs] = [anchorsOf(main), anchorsOf(competing.data)];
  const shared = new Set([...mine].filter((id) => theirs.has(id)));
  const failed = left.error ?? (other ? right.error : null);
  const name = (id: string) => incidents.data?.find((i) => i.local_id === id)?.label;
  const path = `/c/${code}/analysis/incidents/${encodeURIComponent(localId)}`;
  return (
    <Workspace id="incident-source-chains">
      <div className="an-centre">
        <PageHeader title="Compare source chains"
          lead={<><Link to={`/c/${code}/analysis/incidents`}>Incidents</Link> › <RefLink to={path}><span className="id">{localId}</span></RefLink> ›</>}
          actions={<>
            <Link className="an-present" to={path}>Open incident</Link>
            <MoreMenu label="More for this view" items={[
              copyLinkItem(kit, `${path}/compare${other ? `?against=${encodeURIComponent(other)}` : ""}`, "Copy link to this view"),
            ]} />
          </>} />
        <div className="vb-bar">
          <FilterBar label="Source chains" fields={[]} value={{}} trailing={<>
            <span className="vb-lead">
              <span className="vb-pill">
                <PickMenu label="Compare with" value={other ?? ""} onChange={(id) => setParams(id ? { against: id } : {})}
                  options={[
                    { value: "", label: "Competing accounts" },
                    ...(incidents.data ?? []).filter((i) => i.local_id !== localId).map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` })),
                  ]} />
              </span>
            </span>
            {main && competing.data && <span className="vb-count">{shared.size} shared {shared.size === 1 ? "passage" : "passages"}</span>}
            <MarkHelp />
          </>} />
        </div>
        <div className="an-body">
          {incidents.isError && <Alert type="error" showIcon banner title={incidents.error.message} />}
          <p className="cmp-intro">Each side lists who said what, when, and the page it rests on. Two events share a row when they are the same event, one is recorded as an alternative explanation of the other, or both rest on the same passage.</p>
          {pairs.isError && (
            <Alert type="warning" showIcon banner title={<span className="cmp-marks-failed">
              Could not compare the dates.
              <Button size="small" loading={pairs.isFetching} onClick={() => void pairs.refetch()}>Try again</Button>
            </span>} />
          )}
          {failed ? <Alert type="error" showIcon banner title={failed.message} />
            : !main || !competing.data || pairs.isPending ? <div className="cmp-loading"><Skeleton active /></div> : <>
              {pairs.data && main.length > 0 && competing.data.length > 0 && pairCount(pairs.data) === 0 && (
                <p className="an-none cmp-no-pairs">{other ? "These two incidents share no event or passage." : "The main and competing accounts share no event or passage."}</p>
              )}
              <table className="cmp-pairs">
                <thead>
                  <tr>
                    <SideHead code={code} incident={localId} title={other ? localId : "Main accounts"} sub={name(localId)} />
                    <th scope="col" className="cmp-pair-mark"><span className="muted">Side by side</span></th>
                    <SideHead code={code} incident={other ?? localId} title={other ?? "Competing accounts"} sub={other ? name(other) : `In ${localId}`} />
                  </tr>
                </thead>
                <tbody>
                  {chainRows(main, competing.data, pairs.data).map((row) => (
                    <tr key={`${row.left?.event_id ?? ""}-${row.right?.event_id ?? ""}`}>
                      <td>{row.left ? <ChainEvent code={code} incident={localId} row={row.left} shared={shared} /> : <None known={!!row.pair} />}</td>
                      <td className="cmp-pair-mark">
                        {row.pair?.because && <div className="cmp-because">{BECAUSE[row.pair.because]}</div>}
                        {row.pair && row.pair.because !== "same_event" && <AccountMark words={markWords(row.pair.because === "shared_passage" ? { ...row.pair, page: null } : row.pair)} />}
                      </td>
                      <td>{row.right ? <ChainEvent code={code} incident={other ?? localId} row={row.right} shared={shared} /> : <None known={!!row.pair} />}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!main.length && !competing.data.length && <p className="an-none cmp-no-pairs">No visible events here.</p>}
            </>}
        </div>
      </div>
    </Workspace>
  );
}

function useChain(code: string, incident: string | null) {
  return useQuery({
    queryKey: ["incident", code, incident, "source-chain"],
    queryFn: () => api<Chain[]>(`proceedings/${code}/analysis/incidents/${encodeURIComponent(incident!)}/source-chain`),
    enabled: !!incident,
  });
}

function SideHead({ code, incident, title, sub }: { code: string; incident: string; title: string; sub?: string }) {
  return (
    <th scope="col">
      <h3><RefLink to={`/c/${code}/analysis/incidents/${encodeURIComponent(incident)}`}>{title}</RefLink></h3>
      {sub && <p className="cmp-sub">{sub}</p>}
    </th>
  );
}

const None = ({ known }: { known: boolean }) =>
  known ? <span className="muted" title={NOTHING_RECORDED}>Nothing recorded</span> : null;

function ChainEvent({ code, incident, row, shared }: { code: string; incident: string; row: Chain; shared: Set<number> }) {
  const href = `/c/${code}/analysis/incidents/${encodeURIComponent(incident)}`;
  return (
    <>
      <div className="cmp-event">
        <RefLink to={`${href}?event=${row.event_id}`}>{row.event}</RefLink>
        <StatusChip tone={row.role_key === "core" ? "info" : "neutral"}>{row.role}</StatusChip>
      </div>
      <div className="cl-meta">{dateText(row.date) || "Date unknown"}</div>
      {row.accounts.length === 0 && <p className="an-none">No visible sourced accounts.</p>}
      {row.accounts.map((a) => (
        <div className="cmp-account" key={a.id}>
          <div className="cmp-event">
            <span><strong>{speaker(a)}</strong> {a.kind}</span>
            {a.source && shared.has(a.source.anchor_id) && <StatusChip>Shared passage</StatusChip>}
          </div>
          {a.attribution && <div>{a.attribution}</div>}
          <div className="cl-meta">
            Said {saidOn(a)}
            {eventDate(a) !== (dateText(row.date) || "Date unknown") && ` · dates the event ${eventDate(a)}`}
            {a.source && <> · based on <SourceLink code={code} source={a.source} /></>}
          </div>
        </div>
      ))}
      {row.relations.map((r) => (
        <div className="cmp-account" key={`r${r.id}`}>
          <div>{r.kind} → <RefLink to={`${href}?event=${r.target_id}`}>{r.target}</RefLink></div>
          <div className="cmp-event cl-meta">
            <span>{r.proponent ? `Put forward by ${r.proponent}` : "Working hypothesis"}</span>
            <ReviewState review={r.review.toLowerCase() as ReviewStatus} dispute={DISPUTE[r.dispute]} />
          </div>
          {r.sources.map((s) => <div key={s.anchor_id} className="cl-meta"><SourceLink code={code} source={s} /></div>)}
        </div>
      ))}
    </>
  );
}
