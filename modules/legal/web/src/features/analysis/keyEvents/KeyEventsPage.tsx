import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Alert, Result, Skeleton } from "antd";
import { useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { copyLinkItem, useMenuKit } from "../../claims/menuKit";
import { CoverageButton, PresentButton } from "../AnalysisLayout";
import { graphApi } from "../api";
import "../analysis.css";
import type { KeyEventSort } from "../insights/types";
import { useReportCoverage } from "../insights/CoverageNote";
import { keyEventDetailQuery, keyEventsQuery, readRequest, SORTS, writeRequest, type KeyEventsRequest } from "./api";
import { DEFAULT_COLUMNS, readColumns, saveColumns, shownColumns, type ColumnKey } from "./columns";
import { KeyEventDetails } from "./KeyEventDetails";
import { KeyEventsDisplay } from "./KeyEventsDisplay";
import { KeyEventsTable } from "./KeyEventsTable";
import "../../claims/claims.css";
import "../timeline/timeline.css";
import "./keyEvents.css";

/**
 * Key events: structural indicators of the event projection, one column each,
 * beside the user's own priority. Indicators describe connections in a projection; they are never combined into a
 * score and never stand for importance, weight or truth.
 * Filter bar: claim, incident, sort (one indicator), Display (what joins events, columns, cases) · centre: table ·
 * right: how to read the page, or the event's details and the priority review.
 * URL: /c/:code/analysis/key-events?compare=C2&mode=strict&links=relations,sources&sort=degree&claim=A12&incident=INC-1&event=12
 */
export function KeyEventsPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const req = useMemo(() => readRequest(params), [params]);
  const kit = useMenuKit();
  const [chosen, setChosen] = useState(readColumns);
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

  const chooseColumns = (keys: ColumnKey[]) => {
    saveColumns(keys);
    setChosen(keys);
  };
  const columns = shownColumns(chosen, sort);
  const usual = columns.length === DEFAULT_COLUMNS.length && columns.every((c) => DEFAULT_COLUMNS.includes(c.key));

  return (
    <Workspace
      id="analysis-key-events"
      limits={{ right: { def: 348, min: 320, max: 800 } }}
      reveal={{ right: eventId ? String(eventId) : undefined }}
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
        <PageHeader title="Key events"
          sub={p && (
            <span role="status">
              {p.events} events, joined by {p.edges} {p.edges === 1 ? "link" : "links"}
              {data && data.cases.length > 1 ? ` · ${data.cases.join(", ")}` : ""}
            </span>
          )}
          actions={<>
            <CoverageButton />
            <PresentButton />
            <MoreMenu label="More for this view" items={[
              copyLinkItem(kit, `${window.location.pathname}${window.location.search}`, "Copy link to this view"),
            ]} />
          </>} />
        <div className="vb-bar">
          <FilterBar label="Key event filters"
            fields={[
              { key: "claim", label: "Claim", section: "Claim", multiple: false,
                options: (claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` })) },
              { key: "incident", label: "Incident", section: "Incident", multiple: false,
                options: (incidents.data ?? []).map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` })) },
            ]}
            value={{ claim: req.claim ? [req.claim] : [], incident: req.incident ? [req.incident] : [] }}
            onChange={(next) => setRequest({ claim: next.claim?.[0], incident: next.incident?.[0] })}
            onClearAll={req.claim || req.incident ? () => setRequest({ claim: undefined, incident: undefined }) : undefined}
            trailing={<>
              <span className="vb-lead" />
              <PickMenu label="Sort" value={sort} onChange={(v) => setRequest({ sort: v as KeyEventSort })} options={SORTS} />
              <KeyEventsDisplay links={req.links} onLinks={(links) => setRequest({ links })} columns={chosen} onColumns={chooseColumns}
                comparing={req.compare.length > 0 || req.mode === "strict"} />
            </>} />
        </div>
        <div className="an-body">
          {list.isPending ? (
            <div className="u5-pad"><Skeleton active /></div>
          ) : list.isError ? (
            <Alert type="error" showIcon banner title={(list.error as Error).message} />
          ) : data ? (
            <div className="ke-main">
              {data.rows.length === 0 ? (
                <EmptyState title={req.claim || req.incident ? "No events match" : "No events yet"}>
                  {req.claim || req.incident ? "Remove a filter to see more." : "Add events to the chronology first."}
                </EmptyState>
              ) : (
                <KeyEventsTable
                  code={code}
                  rows={data.rows}
                  columns={columns}
                  usual={usual}
                  sort={data.sort ?? sort}
                  selected={eventId}
                  onSelect={select}
                  onSort={(s) => setRequest({ sort: s })}
                />
              )}
            </div>
          ) : null}
        </div>
      </div>
    </Workspace>
  );
}
