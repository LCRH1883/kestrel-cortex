import { CalendarOutlined, FileTextOutlined, MailOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, correspondenceUrl, documentsUrl } from "@caseorg/ui/links/urls";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { groupsApi, groupsQueryKey, readPartyFilters, writePartyFilters } from "@caseorg/ui/parties/api";
import { EMPTY_PARTY_SELECTION, PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Select, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { CourtCalendarModal } from "../calendar/CourtCalendarModal";
import { useMenuKit } from "../claims/menuKit";
import { getCourtTimeline } from "./api";
import { BarMenu } from "./BarMenu";
import { CourtEventPanel } from "./CourtEventPanel";
import { CLASS_FILTERS, EVENT_KINDS, EVENT_TABS, eventTab, kindCounts } from "./courtEvents";
import { partyWords, rowKeys, useListSearch, useWidth } from "./courtList";
import { CourtSteps } from "./CourtSteps";
import { RecordEventModal } from "./RecordEventModal";
import { courtEventMenu } from "./registerMenus";
import type { ProceduralEventRow } from "./types";

const LIST = "court events";

/** The court process timeline: filings, amendments, service, correspondence deliveries, hearings and orders. */
export function CourtProcessTimeline({ code }: { code: string }) {
  const [kind, setKind] = useListSetting("CourtChronologyPage:kind", "");
  const [homeClass, setHomeClass] = useListSetting<number | null>("CourtChronologyPage:homeClass", null);
  const [searchParams, setSearchParams] = useSearchParams();
  const partyFilter = readPartyFilters(searchParams, "court_");
  const setParties = (value: typeof partyFilter) => setSearchParams((now) => writePartyFilters(now, value, "court_"));
  const [claimLocalId, setClaimLocalId] = useListSetting<string>("CourtChronologyPage:claimLocalId", "");
  const [order, setOrder] = useListSetting<"asc" | "desc">("CourtChronologyPage:order", "asc");
  const [search, setSearch] = useListSearch(LIST);
  // An event opened from the strip (here or on Home), which knows events the filters here leave out.
  const opened = (useLocation().state as { event?: ProceduralEventRow } | null)?.event ?? null;
  const [selectedId, setSelectedId] = useState<number | null>(opened?.id ?? null);
  const [fromStrip, setFromStrip] = useState<ProceduralEventRow | null>(opened);
  const [reveal, setReveal] = useState(opened ? 1 : 0);
  const [recordOpen, setRecordOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [watch, width] = useWidth();
  // ?date=ID (from Inbox → AI suggestions → Created record) opens the court calendar on that court date.
  const focusDate = Number(searchParams.get("date")) || null;
  useEffect(() => {
    if (focusDate) setCalendarOpen(true);
  }, [focusDate]);
  const closeCalendar = () => {
    setCalendarOpen(false);
    if (!focusDate) return;
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("date");
      return next;
    }, { replace: true });
  };
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const select = (id: number) => {
    setSelectedId(id);
    setReveal((n) => n + 1);
  };

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const parties = useMemo(() => proceedings.data?.find((p) => p.code === code)?.parties ?? [], [proceedings.data, code]);
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: !!code });
  const claims = useQuery({
    queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`), enabled: !!code,
  });
  // Every kind is loaded, so each tab can show its number; the chosen kind narrows the rows here.
  const timeline = useQuery({
    queryKey: ["court-timeline", code, "", homeClass, partyFilter, claimLocalId, order],
    queryFn: () => getCourtTimeline(code, { homeClass, parties: partyFilter, claim: claimLocalId || undefined, order }),
    enabled: !!code,
  });
  const all = useMemo(() => timeline.data?.items ?? [], [timeline.data]);
  const counts = useMemo(() => kindCounts(all), [all]);
  const ofKind = useMemo(() => (kind ? all.filter((e) => e.event_kind === kind) : all), [all, kind]);

  const tools = useListTools(ofKind, {
    Date: (r) => r.event_date,
    Event: (r) => r.title || r.event_kind_label,
    Type: (r) => r.family_doc_type,
    By: (r) => r.actor_label,
    Document: (r) => r.family_label,
  }, LIST);
  const items = tools.rows;
  const selected = items.find((e) => e.id === selectedId) ?? (fromStrip?.id === selectedId ? fromStrip : null) ?? items[0] ?? null;
  const narrowed = !!(homeClass || claimLocalId || partyFilter.party_ids.length || partyFilter.group_ids.length || tools.active);
  function clearFilters() {
    setKind("");
    setHomeClass(null);
    setClaimLocalId("");
    tools.clearFilters();
    setParties(EMPTY_PARTY_SELECTION);
  }
  const dated = items.filter((e) => e.event_date);
  const undated = items.filter((e) => !e.event_date);
  const datedAll = all.filter((e) => e.event_date).length;

  const tab = eventTab(kind);
  const fields: FacetField[] = [
    { key: "kind", label: "Other events", section: "Event kind", multiple: false,
      options: EVENT_KINDS.filter((k) => !EVENT_TABS.some((t) => t.key === k.value))
        .map((k) => ({ ...k, count: counts.get(k.value) ?? 0 })) },
    { key: "class", label: "Class", section: "BC document class", multiple: false,
      options: CLASS_FILTERS.map((c) => ({ value: String(c.value), label: c.label })) },
  ];
  const pills = [
    ...(partyFilter.party_ids.length + partyFilter.group_ids.length ? [{
      key: "party", text: `Party: ${partyWords(partyFilter, parties, groups.data ?? [])}`,
      onRemove: () => setParties(EMPTY_PARTY_SELECTION),
    }] : []),
    ...(claimLocalId ? [{ key: "claim", text: `Claim: ${claimLocalId}`, onRemove: () => setClaimLocalId("") }] : []),
  ];

  const showType = !width || width >= 640;
  const showBy = !width || width >= 520;
  const columns: ColumnsType<ProceduralEventRow> = [
    {
      title: tools.heading("Date"), key: "date", width: 134,
      render: (_, r) => (
        <div className="cell2">
          <span className="cell2-plain num">{formatDate(r.event_date, "Undated")}</span>
          {r.event_date && <span className="cell2-sub">{r.certainty_label}</span>}
        </div>
      ),
    },
    {
      title: tools.heading("Event"), key: "event",
      render: (_, r) => (
        <div className="cell2">
          <span className="cell2-main">{r.title || r.event_kind_label}</span>
          <div className="cell2-sub">
            {r.title && r.event_kind !== "filed" && <span>{r.event_kind_label}</span>}
            {r.family_id && r.family_label && (
              <span><FileTextOutlined aria-hidden />{" "}
                <RefLink to={documentsUrl(code, r.family_id)} title="Open in Court case → Documents">{r.family_label}</RefLink></span>
            )}
            {r.source_correspondence && (
              <span><MailOutlined aria-hidden />{" "}
                <RefLink to={correspondenceUrl(code, r.source_correspondence.label)} title="Open correspondence">
                  <span className="mono">{r.source_correspondence.label}</span>
                </RefLink></span>
            )}
            {r.recipients.length > 0 && <span>{r.recipients.length} {r.recipients.length === 1 ? "recipient" : "recipients"}</span>}
            {r.claim && (
              <span><RefLink to={claimUrl(code, r.claim.local_id)} title={r.claim.title}>
                <span className="mono">{r.claim.local_id}</span>
              </RefLink></span>
            )}
          </div>
        </div>
      ),
    },
    ...(showType ? [{
      title: tools.heading("Type"), key: "doc_type", width: 200,
      render: (_: unknown, r: ProceduralEventRow) => r.family_doc_type ? (
        <div className="cell2">
          <span className="cell2-plain">{r.family_doc_type}</span>
          {r.family_form_number ? <span className="cell2-sub">Form {r.family_form_number}</span> : null}
        </div>
      ) : <span className="muted">—</span>,
    }] : []),
    ...(showBy ? [{
      title: tools.heading("By"), key: "actor", width: 120,
      render: (_: unknown, r: ProceduralEventRow) => r.actor_label || <span className="muted">—</span>,
    }] : []),
  ];
  const table = (rows: ProceduralEventRow[], head: boolean) => (
    <Table<ProceduralEventRow> size="small" pagination={false} rowKey="id" columns={columns} dataSource={rows} tableLayout="fixed"
      showHeader={head} rowClassName={(r) => (r.id === selected?.id ? "is-selected" : "")}
      onRow={(r) => {
        const menu = rowMenu.bind(() => courtEventMenu(kit, code, navigate, r, {
          select, filterKind: setKind, filterClaim: setClaimLocalId, record: () => setRecordOpen(true),
          filterParty: (id) => setParties({ party_ids: id ? [id] : [], group_ids: [] }),
          kinds: EVENT_KINDS.map((k) => k.value),
        }));
        return {
          ...menu, ...rowKeys(() => select(r.id), menu.onKeyDown),
          onClick: () => select(r.id), "aria-selected": r.id === selected?.id,
        };
      }} />
  );

  return (
    <>
      <Workspace
        id="court-timeline"
        right={{
          title: "Event",
          label: "Event details",
          content: selected ? <CourtEventPanel code={code} event={selected} />
            : <p className="court-note">Choose an event to see its details and links.</p>,
        }}
        reveal={{ right: reveal }}
        limits={{ right: { def: 348, min: 280, max: 600 } }}
      >
        <PageHeader title="Court timeline"
          sub={timeline.data ? `${datedAll} ${datedAll === 1 ? "event" : "events"} with a date · ${all.length - datedAll || "none"} without` : undefined}
          actions={<>
            <Button icon={<CalendarOutlined aria-hidden />} onClick={() => setCalendarOpen(true)}>Calendar</Button>
            <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setRecordOpen(true)}>Add event</Button>
          </>} />
        <PageTabs>
          <ViewTabs label="Court events" active={tab} controls="court-events" onSelect={setKind}
            tabs={EVENT_TABS.map((t) => ({ key: t.key, label: t.label, count: timeline.data ? (t.key ? counts.get(t.key) ?? 0 : all.length) : undefined }))} />
        </PageTabs>
        <div className="court-page">
          <CourtSteps code={code} onSelect={(event) => { setFromStrip(event); select(event.id); }} onCalendar={() => setCalendarOpen(true)} />
          <FilterBar label="Court timeline filters"
            search={{ value: search, onChange: setSearch, label: "Search court events", placeholder: "Event or document" }}
            fields={fields}
            value={{ kind: kind && !tab ? [kind] : [], class: homeClass ? [String(homeClass)] : [] }}
            onChange={(next, key) => {
              if (key === "kind") setKind(next.kind?.[0] ?? "");
              else setHomeClass(Number(next.class?.[0]) || null);
            }}
            pills={pills}
            onClearAll={clearFilters}
            trailing={<>
              <BarMenu label="Party">
                <PartySelectionSelect includeRemoved label="Filter by parties or groups" placeholder="Parties or groups"
                  parties={parties} groups={groups.data ?? []} value={partyFilter} onChange={setParties} />
              </BarMenu>
              <BarMenu label="Claim" name="Related claim">
                <Select allowClear showSearch optionFilterProp="label" aria-label="Related claim" placeholder="Choose a claim"
                  value={claimLocalId || undefined} onChange={(v) => setClaimLocalId(v ?? "")}
                  options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))} />
              </BarMenu>
              <PickMenu label="Order" hideLabel value={order} onChange={(next) => { tools.clearSort(); setOrder(next); }}
                options={[{ value: "asc", label: "Oldest first" }, { value: "desc", label: "Newest first" }]} />
              {tools.controls}
            </>} />
          <div ref={watch} id="court-events" className="court-list" data-court-list role="region" aria-label="Court events">
            {timeline.isPending ? <Skeleton active className="court-pad" /> : timeline.isError ? (
              <Alert className="court-pad" type="error" showIcon title={timeline.error.message} />
            ) : items.length === 0 ? (
              narrowed || kind ? (
                <EmptyState title="No events match these filters" actions={<Button onClick={clearFilters}>Clear filters</Button>} />
              ) : (
                <EmptyState title="No court events yet"
                  actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setRecordOpen(true)}>Add event</Button>}>
                  Filings, service, hearings and orders appear here in date order.
                </EmptyState>
              )
            ) : (
              <>
                {dated.length > 0 && table(dated, true)}
                {undated.length > 0 && <h2 className="court-list-group">Without a date<span>{undated.length}</span></h2>}
                {undated.length > 0 && table(undated, dated.length === 0)}
              </>
            )}
          </div>
        </div>
      </Workspace>
      {rowMenu.menu}
      <RecordEventModal code={code} open={recordOpen} onClose={() => setRecordOpen(false)} parties={parties} />
      <CourtCalendarModal code={code} open={calendarOpen} onClose={closeCalendar} focusId={focusDate} />
    </>
  );
}
