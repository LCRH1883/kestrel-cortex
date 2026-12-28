import { DiffOutlined, FieldTimeOutlined, NodeIndexOutlined, PlusOutlined, PrinterOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { sourceWhere, type SourceRef } from "@caseorg/core-web/features/chronology/types";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, PanelSection } from "@caseorg/ui/shell/parts";
import { LeftPanelLead, Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { copyLinkItem, useMenuKit } from "../../claims/menuKit";
import { usePresentHref } from "../AnalysisLayout";
import { analysisHref } from "../selection";
import { useChronologyAiJobs } from "../suggestions/FindJobs";
import { allMembers, incidentApi, sectionsOf, spanLabel, writeError, type FindKind, type IncidentSource, type RelationRow } from "./api";
import { FIND_LABEL, FindPanel } from "./FindPanel";
import { IncidentDetails } from "./IncidentDetails";
import { useIncidentPanel } from "./IncidentList";
import { IncidentSummaryView } from "./IncidentSummary";
import { AddEventForm, type FormContext } from "./MemberForms";
import "../../claims/claims.css";
import "../analysis.css";
import "../timeline/timeline.css";
import "./incidents.css";

type RightTab = "details" | "find" | "source";

/**
 * Incident workspace.
 * Left: incidents (parts under their parent) and "New incident" · centre: the incident in order (before, during,
 * after), then competing accounts, undated events, people, legal issues, sources and relations · right:
 * Details (EventDetail for ?event=, else the incident) | Find | Source.
 * URL: /c/:code/analysis/incidents/:localId?event=&compare=&mode= (shared keys, see ../selection.ts), plus the
 * reader's ?source=&v=&page=&anchor=.
 */
export function IncidentsPage() {
  const { code = "", localId } = useParams();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const kit = useMenuKit();
  const present = usePresentHref();
  const source = useSourceParams();
  const selectedEvent = Number(params.get("event")) || undefined;
  const compare = params.getAll("compare");
  const mode = params.get("mode") ?? undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [findKind, setFindKind] = useState<FindKind>();
  const [findCount, setFindCount] = useState(0);
  const [addingEvent, setAddingEvent] = useState(false);
  // Set while an incident is being deleted, so its detail is not re-fetched (a 404) on the way out.
  const [deleting, setDeleting] = useState<string>();

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const list = useQuery({ queryKey: ["incident-list", code], queryFn: () => incidentApi.list(code), enabled: !!proceeding });
  const detail = useQuery({
    queryKey: ["incident", code, localId],
    queryFn: () => incidentApi.detail(code, localId!),
    enabled: !!proceeding && !!localId && deleting !== localId,
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2,
  });
  const chronology = useQuery({ queryKey: ["chronology", code, "incident-picker"], queryFn: () => incidentApi.chronology(code), enabled: !!proceeding });
  const claims = useQuery({ queryKey: ["incident-claims", code], queryFn: () => incidentApi.claims(code), enabled: !!proceeding });
  const event = useQuery({
    // Re-fetched under this case's scope; never reused across a case change.
    queryKey: ["incident-event", code, selectedEvent],
    queryFn: () => incidentApi.event(code, selectedEvent!),
    enabled: !!proceeding && !!selectedEvent,
    retry: false,
  });
  useChronologyAiJobs(code, { incident: localId, event: selectedEvent });
  // Older servers do not send `relations` on the detail; fall back to the case's relation list.
  const relationsFallback = useQuery({
    queryKey: ["incident-relations", code],
    queryFn: () => incidentApi.relations(code),
    enabled: !!detail.data && detail.data.relations === undefined,
  });

  const sections = useMemo(() => (detail.data ? sectionsOf(detail.data) : null), [detail.data]);
  const members = useMemo(() => (sections ? allMembers(sections) : []), [sections]);
  const memberEventIds = useMemo(() => new Set(members.map((m) => m.event.id)), [members]);
  const relations: RelationRow[] | undefined = useMemo(() => {
    if (!detail.data) return undefined;
    if (detail.data.relations !== undefined) return detail.data.relations;
    return (relationsFallback.data ?? []).filter(
      (r) => (r.from_event && memberEventIds.has(r.from_event.id)) || (r.to_event && memberEventIds.has(r.to_event.id)),
    );
  }, [detail.data, relationsFallback.data, memberEventIds]);

  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);

  // Open the first incident (as listed on the left) when the tab is entered without one. Only once per case, so
  // an empty centre the user chose (e.g. after deleting an incident) stays empty.
  const settled = useRef<string>(undefined);
  useEffect(() => {
    if (localId) settled.current = code;
    if (settled.current === code || !list.data?.length) return;
    settled.current = code;
    const ids = new Set(list.data.map((i) => i.local_id));
    const first = list.data.find((i) => !i.parent || !ids.has(i.parent.local_id)) ?? list.data[0];
    const q = params.toString();
    navigate(`/c/${code}/analysis/incidents/${encodeURIComponent(first.local_id)}${q ? `?${q}` : ""}`, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [localId, list.data, code]);

  // Arriving with ?event=: bring the member row into view once.
  const landed = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!selectedEvent || !detail.data) return;
    const key = `${localId}:${selectedEvent}`;
    const el = document.getElementById(`inc-event-${selectedEvent}`);
    el?.scrollIntoView({ block: landed.current === undefined ? "center" : "nearest" });
    landed.current = key;
  }, [selectedEvent, detail.data, localId]);

  function update(changes: Record<string, string | undefined>, replace = true) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === undefined) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }
  function selectEvent(id: number | undefined) {
    update({ event: id ? String(id) : undefined });
    if (id) setRightTab("details");
  }
  function runFind(kind: FindKind) {
    setFindKind(kind);
    setFindCount((n) => n + 1);
    setRightTab("find");
  }
  function openIncident(id: string) {
    const q = new URLSearchParams();
    compare.forEach((c) => q.append("compare", c));
    if (mode) q.set("mode", mode);
    navigate(`/c/${code}/analysis/incidents/${encodeURIComponent(id)}${q.size ? `?${q}` : ""}`);
  }
  function openSource(s: IncidentSource | SourceRef, inCase = code) {
    if (inCase !== code) {
      const q = new URLSearchParams({ v: String(s.version), page: String(s.page_start ?? 1), anchor: String(s.anchor_id) });
      navigate(`/c/${inCase}/read/${encodeURIComponent(s.label)}?${q}`);
      return;
    }
    source.open({ label: s.label, v: s.version, page: s.page_start ?? 1, anchor: s.anchor_id });
    setRightTab("source");
  }

  function refresh() {
    qc.invalidateQueries({ queryKey: ["incident", code] });
    qc.invalidateQueries({ queryKey: ["incident-list", code] });
    qc.invalidateQueries({ queryKey: ["incidents", code] });
    qc.invalidateQueries({ queryKey: ["incident-find", code] });
    qc.invalidateQueries({ queryKey: ["incident-event", code] });
    qc.invalidateQueries({ queryKey: ["incident-relations", code] });
    qc.invalidateQueries({ queryKey: ["chronology", code] });
    qc.invalidateQueries({ queryKey: ["graph", code] });
  }

  const share = useMutation({
    mutationFn: ({ id, to }: { id: number; to: string }) =>
      api(`proceedings/${code}/events/${id}/share`, { method: "POST", body: JSON.stringify({ to }) }),
    onSuccess: (_r, v) => {
      refresh();
      message.success(`Event linked to ${v.to}. Its accounts appear there only where their sources are permitted.`);
    },
    onError: (e: Error) => message.error(e.message),
  });
  const remove = useMutation({
    mutationFn: () => incidentApi.remove(code, localId!),
    onMutate: () => setDeleting(localId),
    onSuccess: () => {
      message.success(`${localId} deleted. Its events are kept.`);
      // Leave the page first so nothing re-fetches the deleted incident; then drop it and refresh the lists.
      navigate(`/c/${code}/analysis/incidents`);
      setTimeout(() => {
        qc.removeQueries({ queryKey: ["incident", code, localId] });
        qc.removeQueries({ queryKey: ["incident-find", code, localId] });
        qc.invalidateQueries({ queryKey: ["incident-list", code] });
        qc.invalidateQueries({ queryKey: ["incidents", code] });
        qc.invalidateQueries({ queryKey: ["graph", code] });
      }, 0);
    },
    onError: (e) => {
      setDeleting(undefined);
      message.error(writeError(e));
    },
  });

  const inc = detail.data;
  const left = useIncidentPanel({
    code,
    incidents: list.data,
    loading: list.isPending,
    error: list.isError ? (list.error as Error).message : undefined,
    selected: localId,
    onSelect: openIncident,
    onCreated: (created) => {
      refresh();
      message.success(`${created.local_id} created.`);
      openIncident(created.local_id);
    },
  });
  const anchors = useAnchors(inc?.sources, chronology.data?.events);

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }
  const ctx: FormContext | null =
    inc && localId
      ? {
          code,
          localId,
          events: chronology.data?.events ?? [],
          parties: chronology.data?.party_options ?? [],
          claims: claims.data ?? [],
          anchors,
          memberEventIds,
          onChanged: refresh,
        }
      : null;
  const others = (proceedings.data ?? []).filter((p) => p.code !== code);
  const span = inc && sections ? spanLabel(inc, sections) : null;
  const timelineHref = (() => {
    const href = analysisHref(code, "timeline", { incident: localId, event: selectedEvent, compare, mode });
    return `${href}${href.includes("?") ? "&" : "?"}lens=incident`;
  })();
  const mapHref = inc ? analysisHref(code, "map", { incidentNode: `incident:${inc.id}`, compare, mode }) : undefined;
  const notFound = detail.error instanceof ApiError && detail.error.status === 404;

  const details = (
    <IncidentDetails
      code={code}
      inc={inc}
      span={span}
      members={members}
      event={selectedEvent ? event : undefined}
      parties={chronology.data?.party_options ?? []}
      others={others}
      multiCase={compare.length > 0}
      deleting={remove.isPending}
      onDelete={() => remove.mutate()}
      onOpenSource={openSource}
      onShare={(id, to) => share.mutate({ id, to })}
      onSelectEvent={selectEvent}
      onChanged={refresh}
    />
  );

  return (
    <LeftPanelLead.Provider value={null}>
    <Workspace
      id="analysis-incidents"
      limits={{ left: { def: 260, max: 480 }, right: { def: 320, min: 320, max: 900 } }}
      reveal={{ right: [source.label, source.anchor, selectedEvent, findCount].filter(Boolean).join("|") || undefined }}
      left={left}
      right={{
        label: "Details, finders and source",
        title: "Details",
        popOut: rightTab === "details" && selectedEvent ? { kind: "event", code, id: String(selectedEvent) } : undefined,
        tabs: [
          { key: "details", label: "Details", children: details },
          {
            key: "find",
            label: "Find",
            children:
              localId && inc ? (
                <FindPanel
                  code={code}
                  localId={localId}
                  kind={findKind}
                  compare={compare}
                  mode={mode}
                  memberEventIds={memberEventIds}
                  selectedEvent={selectedEvent}
                  onKind={runFind}
                  onSelectEvent={(id) => update({ event: String(id) })}
                  onAdded={refresh}
                />
              ) : (
                <p className="an-pad an-note">Choose an incident first.</p>
              ),
          },
          { key: "source", label: "Source", children: <SourcePane code={code} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <PageHeader title="Incidents" sub={list.data && `${list.data.length} in this case`} actions={inc && <>
          <Link className="an-present" to={`/c/${code}/analysis/incidents/${encodeURIComponent(inc.local_id)}/compare`}>
            <DiffOutlined aria-hidden /> Compare source chains
          </Link>
          <Button type="primary" icon={<PlusOutlined />} aria-expanded={addingEvent} onClick={() => setAddingEvent((a) => !a)}>
            Add event
          </Button>
          <MoreMenu label={`More for ${inc.local_id}`} items={[
            { key: "timeline", label: "Open in timeline", icon: <FieldTimeOutlined />, onSelect: () => navigate(timelineHref) },
            ...(mapHref ? [{ key: "map", label: "Open on map", icon: <NodeIndexOutlined />, onSelect: () => navigate(mapHref) }] : []),
            { type: "divider" as const },
            ...(["earlier", "later", "common"] as FindKind[]).map((k) => ({
              key: k, label: FIND_LABEL[k], icon: <SearchOutlined />, onSelect: () => runFind(k),
            })),
            { type: "divider" as const },
            ...(present ? [{ key: "present", label: "Prepare presentation", icon: <PrinterOutlined />, onSelect: () => navigate(present) }] : []),
            copyLinkItem(kit, `/c/${code}/analysis/incidents/${encodeURIComponent(inc.local_id)}`),
          ]} />
        </>} />
        <div className="an-body inc-body">
          {!localId ? (
            <EmptyState title={list.data?.length === 0 ? "No incidents yet" : "Choose an incident"}>
              An incident groups events for review: what came before, what happened, what followed, and competing accounts.
            </EmptyState>
          ) : notFound ? (
            <Result status="404" title="No such incident in this proceeding" subTitle={`${localId} is not an incident of ${code}.`} />
          ) : detail.isPending ? (
            <div className="u5-pad"><Skeleton active /></div>
          ) : detail.isError ? (
            <Alert type="error" showIcon banner title={(detail.error as Error).message} />
          ) : (
            ctx &&
            sections && (
              <>
                {addingEvent && (
                  <PanelSection title="Add event">
                    <AddEventForm ctx={ctx} onClose={() => setAddingEvent(false)} />
                  </PanelSection>
                )}
                <IncidentSummaryView
                  detail={{ ...detail.data, relations }}
                  sections={sections}
                  span={span}
                  incidents={list.data ?? []}
                  ctx={ctx}
                  selectedEvent={selectedEvent}
                  multiCase={compare.length > 0}
                  onSelectEvent={selectEvent}
                  onOpenSource={(s) => openSource(s)}
                  onReload={() => qc.invalidateQueries({ queryKey: ["incident", code, localId] })}
                />
              </>
            )
          )}
        </div>
      </div>
    </Workspace>
    </LeftPanelLead.Provider>
  );
}

/** Passages offered as optional support for a proposed relationship: the incident's sources, then account sources. */
function useAnchors(
  sources: IncidentSource[] | undefined,
  events: { accounts: { source: SourceRef | null }[] }[] | undefined,
): FormContext["anchors"] {
  return useMemo(() => {
    const seen = new Map<number, FormContext["anchors"][number]>();
    for (const s of sources ?? []) seen.set(s.anchor_id, { anchor_id: s.anchor_id, label: s.label, where: sourceWhere(s) });
    for (const e of events ?? [])
      for (const a of e.accounts ?? [])
        if (a.source && !seen.has(a.source.anchor_id))
          seen.set(a.source.anchor_id, { anchor_id: a.source.anchor_id, label: a.source.label, where: sourceWhere(a.source) });
    return [...seen.values()];
  }, [sources, events]);
}
