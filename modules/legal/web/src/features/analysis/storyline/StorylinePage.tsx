import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Result, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { chronologyEventUrl, readerUrl } from "@caseorg/ui/links/urls";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { CanvasControls } from "@caseorg/ui/shell/CanvasControls";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { sourceWhere, type ChronEvent, type SourceRef, type Timeline as ChronTimeline } from "@caseorg/core-web/features/chronology/types";
import { graphApi } from "../api";
import "../../claims/claims.css";
import "../analysis.css";
import { analysisHref, sharedContext } from "../selection";
import { TimelineInspector } from "../timeline/TimelineInspector";
import { asTimelineItem, focusParam, readStorylineRequest, storylineApi } from "./api";
import { TimelineHeader } from "../timeline/TimelineHeader";
import { OnStoryline } from "./OnStoryline";
import type { PatternContext } from "./PatternForms";
import { PatternList } from "./PatternList";
import { PatternPane } from "./PatternPane";
import { StorylineBar } from "./StorylineBar";
import { StorylineCanvas, type StorylineCanvasHandle } from "./StorylineCanvas";
import { StorylineLegend } from "./StorylineLegend";
import { StorylineLists } from "./StorylineLists";
import "../timeline/timeline.css";
import "./storyline.css";
import type { PatternDetail, StorylineFocus, StorylineItem } from "./types";

type RightTab = "event" | "pattern" | "source";
const NO_LINKS = new Set<string>();

/**
 * Storyline: a mode of the timeline, with lanes, edge overlays and pattern hypotheses. One focal person, incident
 * or pattern; lanes over time; recorded relations drawn over the lanes and listed in the Links table. Lanes show
 * recorded links, not causation; a pattern is a hypothesis, never a finding.
 * URL: /c/:code/analysis/storyline?focus=party:<id>|incident:<local id>|pattern:<local id>&compare=&mode=&from=&to=
 *      &event=<event id>  (event= is the timeline's own key, so switching back to the Timeline keeps the selection)
 */
export function StorylinePage() {
  const { code = "" } = useParams();
  return <StorylineScreen key={code} code={code} />;
}

function StorylineScreen({ code }: { code: string }) {
  const navigate = useNavigate();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const req = useMemo(() => readStorylineRequest(params), [params]);
  const eventId = Number(params.get("event")) || undefined;
  const patternFocus = req.focusKind === "pattern" ? req.focusId : undefined;
  const [rightTab, setRightTab] = useState<RightTab>(
    source.label ? "source" : eventId ? "event" : patternFocus ? "pattern" : "event",
  );
  const canvas = useRef<StorylineCanvasHandle>(null);
  const centre = useRef<HTMLDivElement>(null);
  const fromCanvas = useRef(false);

  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const others = (proceedings.data ?? []).filter((p) => p.code !== code);
  const incidents = useQuery({
    queryKey: ["incidents", code],
    queryFn: () => graphApi.incidents(code),
    enabled: !!proceeding,
  });
  const chronology = useQuery({
    queryKey: ["chronology", code, `proceedings/${code}/chronology`],
    queryFn: () => api<ChronTimeline>(`proceedings/${code}/chronology`),
    enabled: !!proceeding,
  });
  const patterns = useQuery({
    queryKey: ["patterns", code],
    queryFn: () => storylineApi.patterns(code),
    enabled: !!proceeding,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
  const pattern = useQuery({
    queryKey: ["pattern", code, patternFocus],
    queryFn: () => storylineApi.pattern(code, patternFocus!),
    enabled: !!proceeding && !!patternFocus,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
  const ready = !!req.focusKind && !!req.focusId;
  const storyline = useQuery({
    queryKey: [
      "storyline",
      code,
      focusParam(req.focusKind ?? "party", req.focusId ?? ""),
      req.compare.join(","),
      req.mode,
      req.from,
      req.to,
    ],
    queryFn: () => storylineApi.storyline(code, req),
    enabled: !!proceeding && ready,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });
  const data = storyline.isPlaceholderData && !ready ? undefined : storyline.data;

  const placed = useMemo(() => (data?.items ?? []).filter((i) => !!i.start && i.precision !== "unknown"), [data]);
  const byId = useMemo(() => {
    const m = new Map<string, StorylineItem>();
    for (const it of [...(data?.items ?? []), ...(data?.undated ?? [])]) if (!m.has(it.id)) m.set(it.id, it);
    return m;
  }, [data]);
  const selId = eventId ? `event:${eventId}` : undefined;
  const selItem = selId ? byId.get(selId) : undefined;
  const linked = useMemo(() => {
    if (!selId) return NO_LINKS;
    const out = new Set<string>();
    for (const l of data?.links ?? []) {
      if (l.from === selId) out.add(l.to);
      if (l.to === selId) out.add(l.from);
    }
    out.delete(selId);
    return out;
  }, [selId, data]);
  const knownEvents = useMemo(() => new Set([...byId.values()].map((i) => i.event_id)), [byId]);

  const eventCase = !selItem || selItem.cases.includes(code) ? code : (selItem.cases[0] ?? code);
  const event = useQuery({
    queryKey: ["timeline-event", eventCase, eventId, req.compare.join(","), req.mode],
    queryFn: () => api<ChronEvent>(`proceedings/${eventCase}/events/${eventId}`),
    enabled: !!proceeding && !!eventId,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 2,
  });

  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);
  useEffect(() => {
    if (patternFocus && !eventId && !source.label) setRightTab("pattern");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [patternFocus]);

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
  function setFocus(kind: StorylineFocus, id?: string) {
    update({ focus: id ? focusParam(kind, id) : undefined });
  }
  function selectItem(id: string, viaCanvas = false) {
    const it = byId.get(id);
    if (!it) return;
    fromCanvas.current = viaCanvas;
    update({ event: String(it.event_id) });
    setRightTab("event");
  }
  function selectEvent(id: number) {
    if (byId.has(`event:${id}`)) selectItem(`event:${id}`);
    else {
      fromCanvas.current = false;
      update({ event: String(id) });
      setRightTab("event");
    }
  }

  // Arriving with ?event= or selecting outside the canvas: bring the item into view.
  const shownFor = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!selId || !data || shownFor.current === selId) return;
    shownFor.current = selId;
    if (fromCanvas.current) {
      fromCanvas.current = false;
      return;
    }
    if (!canvas.current?.focus(selId)) {
      centre.current?.querySelector(`[data-item="${CSS.escape(selId)}"]`)?.scrollIntoView({ block: "nearest" });
    }
  }, [selId, data]);

  const share = useMutation({
    mutationFn: ({ id, to }: { id: number; to: string }) =>
      api(`proceedings/${code}/events/${id}/share`, {
        method: "POST",
        body: JSON.stringify({ to }),
      }),
    onSuccess: (_, v) => {
      qc.invalidateQueries({ queryKey: ["storyline"] });
      qc.invalidateQueries({ queryKey: ["timeline-event"] });
      qc.invalidateQueries({ queryKey: ["chronology"] });
      message.success(`Event linked to ${v.to}. Its accounts appear there only where their sources are permitted.`);
    },
    onError: (e: Error) => message.error(e.message),
  });

  function openSource(src: SourceRef, inCase: string) {
    if (inCase && inCase !== code) {
      navigate(
        readerUrl(inCase, src.label, src.version, src.page_start ?? 1, {
          anchor: src.anchor_id,
        }),
      );
      return;
    }
    source.open({
      label: src.label,
      v: src.version,
      page: src.page_start ?? 1,
      anchor: src.anchor_id,
    });
    setRightTab("source");
  }

  /** A reader href (/c/C1/read/<label>?v=&page=&anchor=) as this page with the Source tab open on that passage. */
  function sourceHref(href: string): string {
    const url = new URL(href, window.location.origin);
    const m = url.pathname.match(/\/c\/([^/]+)\/read\/(.+)$/);
    if (!m || m[1] !== code) return `${url.pathname}${url.search}`;
    const q = new URLSearchParams(location.search);
    q.set("source", decodeURIComponent(m[2]));
    for (const k of ["v", "page", "anchor"]) {
      const v = url.searchParams.get(k);
      if (v) q.set(k, v);
      else q.delete(k);
    }
    return `${location.pathname}?${q}`;
  }
  function patternHref(localId: string): string {
    const q = new URLSearchParams(location.search);
    q.set("focus", focusParam("pattern", localId));
    return `${location.pathname}?${q}`;
  }

  const anchors = useMemo(() => {
    const seen = new Map<number, { anchor_id: number; label: string; where: string }>();
    for (const e of chronology.data?.events ?? [])
      for (const a of e.accounts ?? [])
        if (a.source && !seen.has(a.source.anchor_id))
          seen.set(a.source.anchor_id, {
            anchor_id: a.source.anchor_id,
            label: a.source.label,
            where: sourceWhere(a.source),
          });
    return [...seen.values()];
  }, [chronology.data]);

  function afterPatternWrite(d: PatternDetail | null) {
    if (d && patternFocus) qc.setQueryData(["pattern", code, patternFocus], d);
    else qc.invalidateQueries({ queryKey: ["pattern", code] });
    qc.invalidateQueries({ queryKey: ["patterns", code] });
    qc.invalidateQueries({ queryKey: ["storyline", code] });
  }

  const patternCtx: PatternContext = {
    code,
    events: chronology.data?.events ?? [],
    incidents: incidents.data ?? [],
    anchors,
    sourceHref,
    incidentHref: (localId) =>
      analysisHref(code, "incidents", {
        ...sharedContext(params),
        incident: localId,
        event: undefined,
      }),
    selectedEvent: eventId,
    onSelectEvent: selectEvent,
    onSaved: afterPatternWrite,
    onReload: () => {
      qc.invalidateQueries({ queryKey: ["pattern", code] });
      qc.invalidateQueries({ queryKey: ["patterns", code] });
    },
    onDeleted: () => {
      qc.removeQueries({ queryKey: ["pattern", code, patternFocus] });
      qc.invalidateQueries({ queryKey: ["patterns", code] });
      update({ focus: undefined });
      message.success("Pattern deleted.");
    },
  };

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const ctx = { ...sharedContext(params), event: eventId };
  const timelineHref = analysisHref(code, "timeline", {
    compare: req.compare,
    mode: req.mode,
    event: eventId,
    incident: req.focusKind === "incident" ? req.focusId : (params.get("incident") ?? undefined),
    from: req.from,
    to: req.to,
  });
  const focusText = data?.focus.label ?? (req.focusId ? `${req.focusKind} ${req.focusId}` : undefined);
  const summary =
    `Storyline of ${focusText ?? "nothing yet"}: ${placed.length} items in ${data?.lanes.length ?? 0} lanes, ` +
    `${data?.links.length ?? 0} recorded links, ${data?.undated.length ?? 0} undated. The Links table and lists below give the same content as text.`;
  const partyOptions = (() => {
    const seen = new Map<string, string>();
    for (const p of chronology.data?.parties ?? []) seen.set(String(p.id), p.name);
    for (const p of chronology.data?.party_options ?? [])
      if (!seen.has(String(p.id))) seen.set(String(p.id), `${p.name} · ${p.role}`);
    if (req.focusKind === "party" && req.focusId && data?.focus && !seen.has(req.focusId))
      seen.set(req.focusId, data.focus.label);
    return [...seen.entries()].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label));
  })();
  const eventError = event.isError
    ? event.error instanceof ApiError && event.error.status === 404
      ? "This event is not visible in this case."
      : (event.error as Error).message
    : undefined;
  const patternError = pattern.isError
    ? pattern.error instanceof ApiError && pattern.error.status === 404
      ? "This pattern is not recorded in this case."
      : (pattern.error as Error).message
    : undefined;

  const rightTabs = [
    {
      key: "event",
      label: "Event",
      children: (
        <div>
          <TimelineInspector
            code={code}
            event={event.data}
            loading={!!eventId && event.isLoading}
            error={eventError}
            item={selItem ? asTimelineItem(selItem) : undefined}
            eventItem={selItem ? asTimelineItem(selItem) : undefined}
            linkedItems={[]}
            dimension="occurrence"
            multiCase={req.compare.length > 0}
            others={others}
            known={knownEvents}
            ctx={ctx}
            incident={req.focusKind === "incident" ? req.focusId : undefined}
            onSelectItem={(id) => selectItem(id)}
            onSelectEvent={selectEvent}
            onOpenSource={openSource}
            onAddAccount={() => eventId && navigate(chronologyEventUrl(code, eventId))}
            onShare={(to) => eventId && share.mutate({ id: eventId, to })}
          />
          {selItem && <OnStoryline selected={selItem.id} data={data} byId={byId} onSelect={(id) => selectItem(id)} />}
        </div>
      ),
    },
    {
      key: "pattern",
      label: "Patterns",
      children: (
        <>
          <PatternList
            code={code}
            current={patternFocus}
            patterns={patterns.data}
            patternsLoading={patterns.isLoading}
            patternsError={patterns.isError ? (patterns.error as Error).message : undefined}
            patternHref={patternHref}
            onFocus={(id) => setFocus("pattern", id)}
            onCreated={(d) => {
              qc.setQueryData(["pattern", code, d.local_id], d);
              qc.invalidateQueries({ queryKey: ["patterns", code] });
              update({ focus: focusParam("pattern", d.local_id) });
              setRightTab("pattern");
            }}
          />
          {patternFocus && <PatternPane pattern={pattern.data} loading={pattern.isLoading} error={patternError} ctx={patternCtx} />}
        </>
      ),
    },
    { key: "source", label: "Source", children: <SourcePane code={code} /> },
  ];

  return (
    <Workspace
      id="analysis-storyline"
      limits={{
        right: { def: 380, min: 320, max: 900 },
      }}
      reveal={{
        right: [source.label, source.anchor, eventId].filter(Boolean).join("|") || undefined,
      }}
      right={{
        label: "Details and source",
        title: "Details and source",
        tabs: rightTabs,
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre" ref={centre}>
        {/* Timeline and Table go back keeping the selection. */}
        <TimelineHeader view="storyline" sub={focusText}
          onView={(v) => navigate(v === "table" ? `${timelineHref}${timelineHref.includes("?") ? "&" : "?"}show=table`
            : v === "compare" ? `/c/${code}/analysis/compare` : timelineHref)} />
        <StorylineBar req={req} count={data && placed.length} onFocus={setFocus} onWindow={(w) => update({ from: w.from, to: w.to })}
          choices={{
            party: partyOptions,
            incident: (incidents.data ?? []).map((i) => ({ value: i.local_id, label: `${i.local_id} · ${i.label}` })),
            pattern: (patterns.data ?? []).map((x) => ({ value: x.local_id, label: `${x.local_id} · ${x.label}` })),
          }} />
        <div className="an-body tl-body sl-body">
          {!ready ? (
            <EmptyState title="Choose who or what to follow">
              Pick a person or organisation, an incident or a pattern in the bar above to see it over time.
            </EmptyState>
          ) : storyline.isPending ? (
            <div className="u5-pad"><Skeleton active /></div>
          ) : storyline.isError ? (
            <Alert
              type={storyline.error instanceof ApiError && storyline.error.status < 500 ? "info" : "error"}
              showIcon
              banner
              title={(storyline.error as Error).message}
            />
          ) : data ? (
            <>
              <div className="sl-notices">
                {data.notice && (
                  <p className="warn-line sl-notice" role="note">
                    <span className="dot warn" aria-hidden />
                    <span>{data.notice}</span>
                  </p>
                )}
                {data.truncated && (
                  <p className="warn-line sl-notice" role="status">
                    <span className="dot warn" aria-hidden />
                    <span>Showing part of the storyline only. Narrow the window to see the rest.</span>
                  </p>
                )}
                {placed.length === 0 && (
                  <p className="an-note">Nothing dated to show in this window. Undated items are listed below.</p>
                )}
              </div>
              <div className="cv-wrap">
                <StorylineCanvas
                  key={focusParam(req.focusKind!, req.focusId!)}
                  ref={canvas}
                  items={placed}
                  lanes={data.lanes}
                  links={data.links}
                  selected={selId}
                  linked={linked}
                  from={req.from}
                  to={req.to}
                  onSelect={(id) => selectItem(id, true)}
                  onRange={(from, to) => update({ from, to }, true)}
                  summary={summary}
                  code={code}
                  onOpenIncident={(id) => navigate(patternCtx.incidentHref(id))}
                />
                {placed.length > 0 && (
                  <CanvasControls
                    label="Storyline controls"
                    onZoomIn={() => canvas.current?.zoomIn()}
                    onZoomOut={() => canvas.current?.zoomOut()}
                    onFit={() => canvas.current?.fit()}
                  />
                )}
              </div>
              <StorylineLists
                code={code}
                data={data}
                byId={byId}
                selected={selId}
                linked={linked}
                onSelect={(id) => selectItem(id)}
                itemHref={(it) => {
                  const q = new URLSearchParams(location.search);
                  q.set("event", String(it.event_id));
                  return `${location.pathname}?${q}`;
                }}
                onFollow={() => setRightTab("event")}
              />
            </>
          ) : null}
        </div>
        {data && ready && <StorylineLegend />}
      </div>
    </Workspace>
  );
}
