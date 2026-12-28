import { DeleteOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton, Switch } from "antd";
import { useMemo, type CSSProperties } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { MarkHelp } from "@caseorg/core-web/features/chronology/AccountMark";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { DateWindow } from "@caseorg/core-web/features/chronology/viewBar";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import type { ChronEvent, Timeline } from "@caseorg/core-web/features/chronology/types";
import "../../analysis.css";
import {
  alignLanes, laneTitle, laneUrl, MAX_LANES, MIN_LANES, monthBuckets, readLanes, writeLane, type LaneFilter,
} from "./compareLanes";
import {
  accountsOf, comparedPeople, markCounts, marksByEvent, marksUrl, onlyPerson, rowDiffers, saidEvents,
} from "./accountLanes";
import { SaidCell } from "./SaidCell";
import { TimelineHeader } from "../TimelineHeader";
import { DateGraph } from "./DateGraph";
import "./compare.css";

const ISO = /^\d{4}-\d{2}-\d{2}$/;
const NONE_SAID = "Nothing recorded for this person in these dates.";
const KINDS = [
  { value: "core", label: "Core events" },
  { value: "context", label: "Context" },
];

/**
 * Chronology › Compare. Two to four lanes, each a set of chronology filters (allegation, person, kind; a saved view
 * once CF1 adds them), on one shared date axis drawn as table rows. The same event in several lanes sits on one row
 * marked "Same event". A lane can also be "What one person said": their own words, date and page for each event, with a
 * mark for how each compares with lane 1. Each lane's filters are in its column heading. Above: events per month; dragging across it sets
 * the date filter (?from=&to=).
 * URL: /c/:code/analysis/compare?lane=claim=A1;kind=core&lane=party=3&lane=account=4&from=YYYY-MM-DD&to=YYYY-MM-DD&diff=1
 */
export function CompareTimelinesPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const lanes = useMemo(() => readLanes(params), [params]);
  const from = ISO.test(params.get("from") ?? "") ? params.get("from")! : undefined;
  const to = ISO.test(params.get("to") ?? "") ? params.get("to")! : undefined;

  const onlyDiff = params.get("diff") === "1";

  const write = (next: LaneFilter[], window: { from?: string; to?: string } = { from, to }, diff = onlyDiff) => {
    const q = new URLSearchParams();
    next.forEach((l) => q.append("lane", writeLane(l)));
    if (window.from) q.set("from", window.from);
    if (window.to) q.set("to", window.to);
    if (diff) q.set("diff", "1");
    setParams(q, { replace: true });
  };
  const setLane = (i: number, patch: Partial<LaneFilter>) =>
    write(lanes.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  const everyone = useQuery({ queryKey: ["chronology", code, "compare-all"], queryFn: () => api<Timeline>(laneUrl(code, {})) });
  // Lanes with the same filters share one query (react-query warns about duplicate keys in one useQueries).
  const laneKeys = lanes.map(writeLane);
  const uniqueKeys = [...new Set(laneKeys)];
  const fetched = useQueries({
    queries: uniqueKeys.map((key) => ({
      queryKey: ["chronology", code, "compare-lane", key],
      queryFn: () => api<Timeline>(laneUrl(code, lanes[laneKeys.indexOf(key)])),
    })),
  });
  const results = laneKeys.map((key) => fetched[uniqueKeys.indexOf(key)]);
  const parties = everyone.data?.party_options ?? [];
  // People who gave an account of something, whether or not they are listed in the case.
  const speakers = new Map((everyone.data?.events ?? []).flatMap((e) => e.accounts)
    .flatMap((a) => (a.party ? [[a.party.id, a.party.name] as const] : [])));
  const partyName = (id: number) => parties.find((p) => p.id === id)?.name ?? speakers.get(id);
  // Asked for apart from the lanes, so that a failure hides the marks and nothing else.
  const people = comparedPeople(lanes);
  const compared = useQuery({
    queryKey: ["chronology", code, "compare-marks", people.join(",")],
    queryFn: () => api<Timeline>(marksUrl(code, people)),
    enabled: people.length > 0,
  });
  const marks = useMemo(() => (people.length && compared.data?.account_marks ? marksByEvent(compared.data.account_marks) : null),
    [people.length, compared.data]);
  const loading = results.some((r) => r.isPending);
  const failed = results.find((r) => r.isError)?.error as Error | undefined;
  const laneEvents: ChronEvent[][] = results.map((r, i) => saidEvents(lanes[i], r.data?.events ?? []));
  const said = lanes.some((l) => l.account);
  const allRows = alignLanes(laneEvents, from, to);
  const saidIn = (row: (typeof allRows)[number]) => row.cells.flatMap((cell, i) => (cell && lanes[i].account ? accountsOf(lanes[i], cell) : []));
  const rows = marks && onlyDiff ? allRows.filter((r) => rowDiffers(marks.get(r.id) ?? [], saidIn(r))) : allRows;
  const buckets = monthBuckets(alignLanes(laneEvents).map((r) => r.date_start));

  // An account the lane's other filters leave out is "Not in this lane", never "Nothing recorded".
  const hasAccount = (event: number, person: number) =>
    !everyone.data || !!everyone.data.events.find((e) => e.id === event)?.accounts.some((a) => a.party?.id === person);
  const same = rows.filter((r) => r.lanes > 1).length;
  const fields: FacetField[] = [
    { key: "claim", label: "Allegation", section: "Allegation", multiple: false,
      options: (claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` })) },
    { key: "party", label: "Person or organisation", section: "Person or organisation", multiple: false,
      options: parties.map((p) => ({ value: String(p.id), label: p.role ? `${p.name} (${p.role})` : p.name })) },
    { key: "account", label: "Said by", section: "Said by", multiple: false,
      options: [...speakers].map(([id, name]) => ({ value: String(id), label: name })).sort((a, b) => a.label.localeCompare(b.label)) },
    { key: "kind", label: "Kind", section: "Kind", multiple: false, options: KINDS },
  ];

  return (
    <Workspace id="analysis-compare">
      <div className="an-centre">
        <TimelineHeader view="compare"
          onView={(v) => navigate(`/c/${code}/analysis/${v === "storyline" ? "storyline" : `timeline${v === "table" ? "?show=table" : ""}`}`)}
          action={lanes.length < MAX_LANES && (
            <Button icon={<PlusOutlined aria-hidden />} onClick={() => write([...lanes, {}])}>Add lane</Button>
          )} />
        <div className="vb-bar">
          <FilterBar label="Compare filters" trailing={<>
            <span className="vb-lead vb-count" role="status">
              {!loading && !failed && (marks ? markCounts(allRows, marks, people) : `${same} in more than one lane · ${rows.length - same} in one lane only`)}
            </span>
            {people.length > 0 && <>
              <label className="cmp-only-diff">
                <Switch size="small" checked={onlyDiff} disabled={!marks} onChange={(on) => write(lanes, { from, to }, on)} />
                Only show differences
              </label>
              <MarkHelp />
            </>}
            <DateWindow from={from} to={to} onChange={(next) => write(lanes, next)} />
          </>} />
        </div>
        <DateGraph buckets={buckets} from={from} to={to} onRange={(f, t) => write(lanes, { from: f, to: t })} />
        <div className="an-body cmp-body">
          {failed && <Alert type="error" showIcon banner title={failed.message} />}
          {people.length > 0 && compared.isError && (
            <Alert type="warning" showIcon banner title={<span className="cmp-marks-failed">
              Could not compare the dates.
              <Button size="small" loading={compared.isFetching} onClick={() => void compared.refetch()}>Try again</Button>
            </span>} />
          )}
          <table className={`cmp-table${said ? " cmp-table--said" : ""}`} style={{ "--lanes": lanes.length } as CSSProperties}>
            <thead>
              <tr>
                <th scope="col" className="cmp-date">{said ? "Event" : "Date"}</th>
                {lanes.map((lane, i) => (
                  <th scope="col" key={i}>
                    <div className="cmp-lane-head">
                      <span>Lane {i + 1}</span>
                      <b>{laneTitle(lane, partyName)}</b>
                      <span className="cmp-ct">{results[i].isPending ? "–" : laneEvents[i].length}</span>
                      {lanes.length > MIN_LANES && (
                        <MoreMenu label={`More for lane ${i + 1}`} items={[{
                          key: "remove", label: `Remove lane ${i + 1}`, icon: <DeleteOutlined />,
                          onSelect: () => write(lanes.filter((_, j) => j !== i)),
                        }]} />
                      )}
                    </div>
                    <FilterBar label={`Filters of lane ${i + 1}`} fields={fields}
                      value={{ claim: lane.claim ? [lane.claim] : [], party: lane.party ? [String(lane.party)] : [],
                        account: lane.account ? [String(lane.account)] : [], kind: lane.kind ? [lane.kind] : [] }}
                      onChange={(next) => setLane(i, {
                        claim: next.claim?.[0], party: next.party?.[0] ? Number(next.party[0]) : undefined,
                        account: next.account?.[0] ? Number(next.account[0]) : undefined,
                        kind: next.kind?.[0] as LaneFilter["kind"],
                      })} />
                    {lane.account && !loading && !failed && rows.length > 0 && !allRows.some((r) => r.cells[i]) && (
                      <div className="cmp-lane-none">{NONE_SAID}</div>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {!loading && rows.map((row) => (
                <tr key={row.id}>
                  <td className="cmp-date">
                    {row.date_start ? dateText(row.date_label) : "Undated"}
                    {said && <RefLink className="cmp-event-link" to={chronologyEventUrl(code, row.id)}>{row.cells.find((c) => c)!.description}</RefLink>}
                  </td>
                  {row.cells.map((cell, i) => (
                    <td key={i}>
                      {lanes[i].account && (cell || !hasAccount(row.id, lanes[i].account!)) ? (
                        <SaidCell code={code} accounts={cell ? accountsOf(lanes[i], cell) : []}
                          marks={i ? (marks?.get(row.id) ?? []).filter((m) => m.party === lanes[i].account) : []}
                          only={!!marks && onlyPerson(marks.get(row.id) ?? [], people) === lanes[i].account} />
                      ) : cell ? (
                        <>
                          <RefLink to={chronologyEventUrl(code, cell.id)}>{cell.description}</RefLink>
                          {row.lanes > 1 && <div className="cmp-same"><StatusChip>Same event</StatusChip></div>}
                        </>
                      ) : (
                        <span className="muted">Not in this lane</span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {loading && !failed ? (
            <div className="cmp-pad"><Skeleton active /></div>
          ) : !failed && rows.length === 0 && (
            <EmptyState title={marks && onlyDiff && allRows.length ? "No differences in these lanes"
              : lanes.every((l) => l.account) ? NONE_SAID : `No events in these lanes${from || to ? " in these dates" : ""}`}>
              {marks && onlyDiff && allRows.length ? "Turn off “Only show differences” to see every event." : "Change a lane’s filters, or show all dates."}
            </EmptyState>
          )}
        </div>
      </div>
    </Workspace>
  );
}
