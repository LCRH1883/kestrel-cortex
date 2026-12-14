import { BranchesOutlined, ExclamationCircleOutlined, ExpandOutlined, ZoomInOutlined, ZoomOutOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Segmented, Skeleton, Tooltip } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { chronologyEventUrl, readerUrl } from "@caseorg/ui/links/urls";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import type { ChronEvent, SourceRef, Timeline as ChronTimeline } from "@caseorg/core-web/features/chronology/types";
import { graphApi } from "../api";
import "../analysis.css";
import { sharedContext } from "../selection";
import { linkIndex, selectedItemId, splitResponse } from "./adapter";
import { lensReady, LENSES, readRequest, subjectText, timelineApi, timelineSearch, type TimelineRequest } from "./api";
import { ContextLists } from "./ContextLists";
import { factChronologyKey, pendingFacts } from "./factRows";
import { TimelineCanvas, type TimelineCanvasHandle } from "./TimelineCanvas";
import { TimelineInspector } from "./TimelineInspector";
import { TimelineLens } from "./TimelineLens";
import { TimelineTable } from "./TimelineTable";
import { useTimelineMenu } from "./timelineMenus";
import "./timeline.css";

type RightTab = "details" | "source";
const NO_LINKS = new Set<string>();

/**
 * Timeline.
 * Left: lens, compared cases, dimension and window · centre: vis-timeline (or its table) with the context lists
 * that never drop linked or undated items · right: the selected event (chronology EventDetail) or source.
 * URL: /c/:code/analysis/timeline?lens=case|claim|incident|cross|party&claim=&incident=&party=&compare=C2&mode=strict
 *      &dimension=occurrence|statement&from=YYYY-MM-DD&to=YYYY-MM-DD&event=<id>&account=<id>
 * (plus the reader's ?source=&v=&page=&anchor=). account= is this tab's own key: a selected later account.
 */
export function TimelinePage() {
  const { code = "" } = useParams();
  return <TimelineScreen key={code} code={code} />;
}

function TimelineScreen({ code }: { code: string }) {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const req = useMemo(() => readRequest(params), [params]);
  const eventId = Number(params.get("event")) || undefined;
  const accountId = Number(params.get("account")) || undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const display = params.get("show") === "table" ? "table" : "timeline";
  const canvas = useRef<TimelineCanvasHandle>(null);
  const centre = useRef<HTMLDivElement>(null);
  /** Set when the canvas itself made the selection (no need to move it). */
  const fromCanvas = useRef(false);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const others = (proceedings.data ?? []).filter((p) => p.code !== code);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!proceeding && req.lens === "claim",
  });
  const incidents = useQuery({
    queryKey: ["incidents", code],
    queryFn: () => graphApi.incidents(code),
    enabled: !!proceeding,
  });
  // People and organisations: those on this case's events plus the case's parties (party ids, as the chronology).
  const people = useQuery({
    queryKey: ["chronology", code, `proceedings/${code}/chronology`],
    queryFn: () => api<ChronTimeline>(`proceedings/${code}/chronology`),
    enabled: !!proceeding && req.lens === "party",
  });
  const ready = lensReady(req);
  const timeline = useQuery({
    queryKey: ["analysis-timeline", code, timelineSearch(req)],
    queryFn: () => timelineApi.get(code, req),
    enabled: !!proceeding && ready,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
  const showFacts = display === "table" && req.lens === "case" && req.dimension === "occurrence" && !req.compare.length;
  const facts = useQuery({
    queryKey: factChronologyKey(code),
    queryFn: () => pendingFacts(code),
    enabled: !!proceeding && showFacts,
  });

  const split = useMemo(() => splitResponse(timeline.data), [timeline.data]);
  const allItems = useMemo(() => [...split.byId.values()], [split]);
  const links = useMemo(() => linkIndex(timeline.data?.links ?? [], allItems), [timeline.data, allItems]);
  const selId = selectedItemId(eventId, accountId);
  const selItem = selId ? split.byId.get(selId) : undefined;
  const eventItem = eventId ? split.byId.get(`event:${eventId}`) : undefined;
  const linked = useMemo(() => {
    if (!selId) return NO_LINKS;
    const out = new Set(links.get(selId) ?? []);
    if (accountId && eventId) out.add(`event:${eventId}`);
    out.delete(selId);
    return out;
  }, [selId, links, accountId, eventId]);
  const linkedAccounts = useMemo(
    () => [...linked].map((id) => split.byId.get(id)).filter((i): i is NonNullable<typeof i> => !!i && i.type === "account"),
    [linked, split],
  );
  const knownEvents = useMemo(() => new Set(allItems.map((i) => i.event_id)), [allItems]);

  // The event under this tab's own scope: from a case that may see it (never reuse another tab's cached details).
  const scopeItem = selItem ?? eventItem;
  const eventCase = !scopeItem || scopeItem.cases.includes(code) ? code : (scopeItem.cases[0] ?? code);
  const event = useQuery({
    queryKey: ["timeline-event", eventCase, eventId, req.compare.join(","), req.mode],
    queryFn: () => api<ChronEvent>(`proceedings/${eventCase}/events/${eventId}`),
    enabled: !!proceeding && !!eventId,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });

  useEffect(() => {
    setRightTab(source.label ? "source" : "details");
  }, [source.label, source.anchor]);

  function update(changes: Record<string, string | string[] | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          next.delete(k);
          if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
          else if (v !== undefined && v !== "") next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }
  function changeRequest(c: Partial<TimelineRequest>) {
    const out: Record<string, string | string[] | undefined> = {};
    if ("lens" in c) out.lens = c.lens === "case" ? undefined : c.lens;
    if ("claim" in c) out.claim = c.claim;
    if ("incident" in c) out.incident = c.incident;
    if ("party" in c) out.party = c.party;
    if ("compare" in c) out.compare = c.compare;
    if ("mode" in c) out.mode = c.mode === "strict" ? "strict" : undefined;
    if ("dimension" in c) out.dimension = c.dimension === "statement" ? "statement" : undefined;
    if ("from" in c) out.from = c.from;
    if ("to" in c) out.to = c.to;
    update(out);
  }

  function selectItem(id: string, viaCanvas = false) {
    const it = split.byId.get(id);
    if (!it) return;
    fromCanvas.current = viaCanvas;
    if (it.type === "account") {
      update({ event: String(it.describes?.event_id ?? it.event_id), account: it.account_id ? String(it.account_id) : undefined });
    } else {
      update({ event: String(it.event_id), account: undefined });
    }
    setRightTab("details");
  }
  function selectEvent(id: number) {
    if (split.byId.has(`event:${id}`)) selectItem(`event:${id}`);
    else {
      fromCanvas.current = false;
      update({ event: String(id), account: undefined });
    }
  }

  // Arriving with ?event= (another tab, a link) or selecting outside the canvas: bring the item into view.
  const shownFor = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!selId || !timeline.data || shownFor.current === selId) return;
    shownFor.current = selId;
    if (fromCanvas.current) {
      fromCanvas.current = false;
      return;
    }
    // Statement dimension has no event items: fall back to one of the event's accounts.
    const target = split.byId.has(selId) ? selId : ([...(links.get(selId) ?? [])][0] ?? selId);
    const drawn = display === "timeline" && canvas.current?.focus(target);
    if (!drawn) {
      const row = centre.current?.querySelector(`[data-item="${CSS.escape(target)}"]`);
      row?.scrollIntoView({ block: "nearest" });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selId, timeline.data, display]);

  const share = useMutation({
    mutationFn: ({ id, to }: { id: number; to: string }) =>
      api(`proceedings/${code}/events/${id}/share`, { method: "POST", body: JSON.stringify({ to }) }),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ["analysis-timeline"] });
      qc.invalidateQueries({ queryKey: ["timeline-event"] });
      qc.invalidateQueries({ queryKey: ["chronology"] });
      message.success(`Event linked to ${v.to}. Its accounts appear there only where their sources are permitted.`);
    },
    onError: (e: Error) => message.error(e.message),
  });

  function openSource(src: SourceRef, inCase: string) {
    if (inCase && inCase !== code) {
      navigate(readerUrl(inCase, src.label, src.version, src.page_start ?? 1, { anchor: src.anchor_id }));
      return;
    }
    source.open({ label: src.label, v: src.version, page: src.page_start ?? 1, anchor: src.anchor_id });
    setRightTab("source");
  }

  const tlMenu = useTimelineMenu({ code, ctx: sharedContext(params), byId: split.byId, onSelect: (id) => selectItem(id), onOpenSource: openSource });

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const ctx = { ...sharedContext(params), event: eventId };
  const lensLabel = LENSES.find((l) => l.value === req.lens)?.label ?? "Timeline";
  const lensTarget =
    subjectText(timeline.data?.subject) ??
    (req.lens === "claim" ? req.claim : req.lens === "incident" ? req.incident : req.lens === "cross" ? req.compare.join(", ") : undefined);
  const summary =
    `Timeline, ${lensLabel}: ${split.placed.length} items on the line, ${split.earlier.length} earlier and ` +
    `${split.later.length} later outside the window, ${split.undated.length} undated. The Table view lists the same items.`;
  const incidentForLinks = req.lens === "incident" ? req.incident : (eventItem ?? scopeItem)?.incidents?.[0]?.local_id;
  const eventError = event.isError
    ? event.error instanceof ApiError && event.error.status === 404
      ? "This event is not visible in this case."
      : (event.error as Error).message
    : undefined;
  const partyOptions = (() => {
    const seen = new Map<string, string>();
    for (const p of timeline.data?.parties ?? []) seen.set(String(p.id), p.name);
    for (const p of people.data?.parties ?? []) seen.set(String(p.id), p.name);
    for (const p of people.data?.party_options ?? []) if (!seen.has(String(p.id))) seen.set(String(p.id), `${p.name} · ${p.role}`);
    return [...seen.entries()].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label));
  })();

  return (
    <Workspace
      id="analysis-timeline"
      limits={{ left: { def: 300, max: 480 }, right: { def: 420, min: 320, max: 900 } }}
      reveal={{ right: [source.label, source.anchor, eventId, accountId].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Lens",
        title: "Lens",
        content: (
          <TimelineLens
            req={req}
            onChange={changeRequest}
            claims={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
            incidents={(incidents.data ?? []).map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` }))}
            parties={partyOptions}
            loading={{ claims: claims.isLoading, incidents: incidents.isLoading, parties: people.isLoading }}
          />
        ),
      }}
      right={{
        label: "Details and source",
        title: "Details and source",
        tabs: [
          {
            key: "details",
            label: "Details",
            children: (
              <TimelineInspector
                code={code}
                event={event.data}
                loading={!!eventId && event.isLoading}
                error={eventError}
                item={selItem ?? eventItem}
                eventItem={eventItem}
                linkedItems={accountId ? [] : linkedAccounts}
                dimension={req.dimension}
                multiCase={req.compare.length > 0}
                others={others}
                known={knownEvents}
                ctx={ctx}
                incident={incidentForLinks}
                onSelectItem={(id) => selectItem(id)}
                onSelectEvent={selectEvent}
                onOpenSource={openSource}
                onAddAccount={() => eventId && navigate(chronologyEventUrl(code, eventId))}
                onShare={(to) => eventId && share.mutate({ id: eventId, to })}
              />
            ),
          },
          { key: "source", label: "Source", children: <SourcePane code={code} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre" ref={centre}>
        <Toolbar>
          <span className="an-tb-title">Timeline</span>
          <span className="an-tb-claim tl-tb-lens cl-meta" title={lensTarget ? `${lensLabel}: ${lensTarget}` : lensLabel}>
            {lensLabel}
            {lensTarget ? ` · ${lensTarget}` : ""}
            {req.dimension === "statement" ? " · by statement date" : ""}
          </span>
          <Segmented
            size="small"
            aria-label="Show as"
            value={display}
            onChange={(v) => update({ show: v === "table" ? "table" : undefined })}
            options={[
              { value: "timeline", label: "Timeline" },
              { value: "table", label: "Table" },
            ]}
          />
          {display === "timeline" && (
            <>
              <Button size="small" icon={<ExpandOutlined />} onClick={() => canvas.current?.fit()}>
                Fit
              </Button>
              <Button size="small" icon={<ZoomInOutlined />} aria-label="Zoom in" onClick={() => canvas.current?.zoomIn()} />
              <Button size="small" icon={<ZoomOutOutlined />} aria-label="Zoom out" onClick={() => canvas.current?.zoomOut()} />
            </>
          )}
          <Tooltip title="Storyline: follow one person, incident or pattern over time">
            <Button
              size="small"
              icon={<BranchesOutlined aria-hidden />}
              aria-label="Storyline"
              style={{ flex: "none" }}
              onClick={() => {
                // Storyline mode of the timeline: carry compare/mode/event/incident (an incident lens becomes the focus).
                const q = new URLSearchParams();
                req.compare.forEach((c) => q.append("compare", c));
                if (req.mode === "strict") q.set("mode", "strict");
                if (eventId) q.set("event", String(eventId));
                const inc = req.incident ?? params.get("incident");
                if (inc) q.set("incident", inc);
                if (req.lens === "incident" && req.incident) q.set("focus", `incident:${req.incident}`);
                else if (req.lens === "party" && req.party) q.set("focus", `party:${req.party}`);
                navigate(`/c/${code}/analysis/storyline${q.size ? `?${q}` : ""}`);
              }}
            />
          </Tooltip>
          {timeline.data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the first 500 items only. Narrow the window or lens to see
              the rest.
            </span>
          )}
        </Toolbar>
        <div className="an-body tl-body">
          {!ready ? (
            <div className="mp-empty">
              <p>
                {req.lens === "cross"
                  ? "Choose at least one case to compare with, under Cases."
                  : `Choose ${req.lens === "claim" ? "an allegation" : req.lens === "incident" ? "an incident" : "a person or organisation"} under Lens.`}
              </p>
            </div>
          ) : timeline.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : timeline.isError ? (
            <Alert
              type={timeline.error instanceof ApiError && timeline.error.status < 500 ? "info" : "error"}
              showIcon
              banner
              title={(timeline.error as Error).message}
            />
          ) : (
            <>
              {split.placed.length === 0 && !(showFacts && facts.data?.results.some((row) => row.date.sort)) && (
                <Alert type="info" showIcon banner title="Nothing dated to show in this window. Context and undated items are listed below." />
              )}
              <div className="tl-main" hidden={display !== "timeline"}>
                <TimelineCanvas
                  key={`${req.lens}|${req.claim}|${req.incident}|${req.party}|${req.dimension}`}
                  ref={canvas}
                  items={split.placed}
                  groups={timeline.data?.groups ?? []}
                  dimension={req.dimension}
                  selected={selId}
                  linked={linked}
                  from={req.from ?? ""}
                  to={req.to ?? ""}
                  onSelect={(id) => selectItem(id, true)}
                  onRange={(from, to) => update({ from, to }, true)}
                  summary={summary}
                  menu={tlMenu}
                />
                <p className="mp-legend">
                  Solid box: event. Outlined white box marked “Later account”: an account placed by when it was given,
                  with the date it describes. Hatched with a “month”, “year” or “between” tag: the date is only
                  known that far, and no day is implied. “Disputed”: accounts disagree. Dashed accent outline: linked to
                  the selection.
                </p>
                <ContextLists
                  code={code}
                  earlier={split.earlier}
                  later={split.later}
                  undated={split.undated}
                  dimension={req.dimension}
                  selected={selId}
                  linked={linked}
                  onSelect={(id) => selectItem(id)}
                  menu={tlMenu}
                />
              </div>
              {display === "table" && (
                <>
                  {showFacts && facts.error && <Alert type="warning" title={facts.error.message} />}
                  {showFacts && facts.data?.limited && <p className="an-note">Showing the most recent pending fact proposals only.</p>}
                  <TimelineTable
                    code={code}
                    facts={showFacts ? facts.data?.results ?? [] : []}
                    from={req.from ?? ""}
                    to={req.to ?? ""}
                    placed={split.placed}
                    earlier={split.earlier}
                    later={split.later}
                    undated={split.undated}
                    groups={timeline.data?.groups ?? []}
                    dimension={req.dimension}
                    selected={selId}
                    linked={linked}
                    onSelect={(id) => selectItem(id)}
                    menu={tlMenu}
                  />
                </>
              )}
            </>
          )}
        </div>
        {tlMenu.menu}
      </div>
    </Workspace>
  );
}
