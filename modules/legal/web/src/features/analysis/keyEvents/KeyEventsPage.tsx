import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Checkbox, Result, Select, Skeleton } from "antd";
import { useMemo } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { graphApi } from "../api";
import "../analysis.css";
import type { KeyEventSort } from "../insights/types";
import {
  keyEventDetailQuery,
  keyEventsQuery,
  LINK_KINDS,
  readRequest,
  SORTS,
  writeRequest,
  type KeyEventsRequest,
  type LinkKind,
} from "./api";
import { KeyEventDetails } from "./KeyEventDetails";
import { KeyEventsTable } from "./KeyEventsTable";
import { useReportCoverage } from "../insights/CoverageNote";
import { PriorityMark } from "./ui";
import "./keyEvents.css";

/**
 * Key events: structural indicators of the event projection, one column each,
 * beside the user's own priority. Indicators describe connections in a projection; they are never combined into a
 * score and never stand for importance, weight or truth.
 * Left: projection, sort (one indicator), cases, narrow-to · centre: table + what the indicators mean · right: details
 * and the priority review.
 * URL: /c/:code/analysis/key-events?compare=C2&mode=strict&links=relations,sources&sort=degree&claim=A12&incident=INC-1&event=12
 */
export function KeyEventsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const req = useMemo(() => readRequest(params), [params]);
  const eventId = Number(params.get("event")) || undefined;

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!proceeding,
  });
  const incidents = useQuery({ queryKey: ["incidents", code], queryFn: () => graphApi.incidents(code), enabled: !!proceeding });
  const list = useQuery({ ...keyEventsQuery(code, req), enabled: !!proceeding, placeholderData: keepPreviousData });
  const detail = useQuery({ ...keyEventDetailQuery(code, eventId, req), enabled: !!proceeding && !!eventId });
  useReportCoverage(list.data?.coverage, "ke-coverage");

  const setRequest = (changes: Partial<KeyEventsRequest>) => setParams((prev) => writeRequest(prev, { ...req, ...changes }));
  const select = (id: number | undefined) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id) next.set("event", String(id));
      else next.delete("event");
      return next;
    });

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const data = list.data;
  const sort: KeyEventSort = req.sort ?? data?.sort ?? "degree";
  const p = data?.projection;

  return (
    <Workspace
      id="analysis-key-events"
      limits={{ left: { def: 280, max: 460 }, right: { def: 420, min: 320, max: 800 } }}
      reveal={{ right: eventId ? String(eventId) : undefined }}
      left={{
        label: "Projection and filters",
        title: "Projection and filters",
        content: (
          <div className="mp-filters">
            <PanelSection title="Events are joined by">
              <fieldset className="an-pad mp-families">
                <legend className="cl-meta">Connections counted in the projection</legend>
                {LINK_KINDS.map((l) => {
                  const on = req.links.includes(l.value);
                  return (
                    <div key={l.value}>
                      <Checkbox
                        checked={on}
                        disabled={on && req.links.length === 1}
                        onChange={(e) => {
                          const next = e.target.checked ? [...req.links, l.value] : req.links.filter((x) => x !== l.value);
                          setRequest({ links: LINK_KINDS.map((k) => k.value).filter((v): v is LinkKind => next.includes(v)) });
                        }}
                      >
                        {l.label}
                      </Checkbox>
                      <p className="an-note">{l.help}</p>
                    </div>
                  );
                })}
              </fieldset>
            </PanelSection>
            <PanelSection title="Sort">
              <div className="an-pad mp-field">
                <label className="cl-meta" htmlFor="ke-sort">
                  Sort by one indicator
                </label>
                <Select
                  id="ke-sort"
                  size="small"
                  style={{ width: "100%" }}
                  value={sort}
                  onChange={(v: KeyEventSort) => setRequest({ sort: v })}
                  options={SORTS}
                />
                <p className="an-note">Ties are ordered by date. Indicators are never added together.</p>
              </div>
            </PanelSection>
            <PanelSection title="Narrow to">
              <div className="an-pad mp-field">
                <label className="cl-meta" htmlFor="ke-claim-filter">
                  Allegation
                </label>
                <Select
                  id="ke-claim-filter"
                  size="small"
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder="All events"
                  style={{ width: "100%" }}
                  value={req.claim}
                  onChange={(v: string | undefined) => setRequest({ claim: v })}
                  options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
                />
                <label className="cl-meta" htmlFor="ke-incident-filter">
                  Incident
                </label>
                <Select
                  id="ke-incident-filter"
                  size="small"
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder="All events"
                  style={{ width: "100%" }}
                  value={req.incident}
                  onChange={(v: string | undefined) => setRequest({ incident: v })}
                  options={(incidents.data ?? []).map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
                />
              </div>
            </PanelSection>
            {(data?.incident_reviews.length ?? 0) > 0 && (
              <PanelSection title="Incident priorities" count={data!.incident_reviews.length}>
                <div className="ke-inc-reviews">
                  {data!.incident_reviews.map((r) => (
                    <div key={r.id}>
                      <span className="mono">{r.target.kind === "incident" ? r.target.local_id : ""}</span>{" "}
                      <PriorityMark priority={r.priority} />
                      {r.explanation && <div className="an-note">{r.explanation}</div>}
                    </div>
                  ))}
                </div>
              </PanelSection>
            )}
          </div>
        ),
      }}
      right={{
        label: "Details",
        title: "Details",
        content: (
          <KeyEventDetails
            code={code}
            detail={eventId ? detail.data : undefined}
            loading={!!eventId && detail.isPending}
            error={eventId ? detail.error : null}
            list={data}
            compare={req.compare}
            mode={req.mode}
            onSelect={select}
          />
        ),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Key events</span>
          {p && (
            <span className="cl-meta" role="status">
              {p.events} events · {p.edges} joins
              {p.collapsed_parallel > 0 ? ` · ${p.collapsed_parallel} parallel links counted once` : ""}
              {data && data.cases.length > 1 ? ` · ${data.cases.join(", ")} (${data.mode})` : ""}
            </span>
          )}
        </Toolbar>
        <div className="an-body">
          {list.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : list.isError ? (
            <Alert type="error" showIcon banner title={(list.error as Error).message} />
          ) : data ? (
            <>
              <div className="ke-main">
                {data.rows.length === 0 ? (
                  <div className="mp-empty">
                    <p>No events within these filters.</p>
                  </div>
                ) : (
                  <KeyEventsTable
                    code={code}
                    rows={data.rows}
                    sort={data.sort ?? sort}
                    selected={eventId}
                    onSelect={select}
                    onSort={(s) => setRequest({ sort: s })}
                  />
                )}
              </div>
              <section className="ke-meaning" aria-labelledby="ke-meaning-h">
                <h2 id="ke-meaning-h">What these indicators mean</h2>
                <p>{data.projection.description}</p>
                <ul>
                  {data.limits.map((l, i) => (
                    <li key={i}>{l}</li>
                  ))}
                  {data.projection.excluded.map((l, i) => (
                    <li key={`x${i}`}>{l}</li>
                  ))}
                </ul>
              </section>
            </>
          ) : null}
        </div>
      </div>
    </Workspace>
  );
}
