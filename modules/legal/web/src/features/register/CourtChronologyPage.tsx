import {
  CalendarOutlined,
  ClockCircleOutlined,
  FileTextOutlined,
  MailOutlined,
  PlusOutlined,
  SortAscendingOutlined,
  SortDescendingOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Segmented, Select, Skeleton, Space, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { groupsApi, groupsQueryKey, readPartyFilters, writePartyFilters } from "@caseorg/ui/parties/api";
import { PartySelectionSelect } from "@caseorg/ui/parties/PartySelections";
import { ChronologyPage } from "@caseorg/core-web/features/chronology/ChronologyPage";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, correspondenceUrl, documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { getCourtTimeline } from "./api";
import { useMenuKit } from "../claims/menuKit";
import { RecordEventModal } from "./RecordEventModal";
import { CourtCalendarModal } from "../calendar/CourtCalendarModal";
import { courtEventMenu } from "./registerMenus";
import type { ProceduralEventRow } from "./types";
import "./register.css";

const EVENT_KIND_FILTERS = [
  { value: "", label: "All procedural events" },
  { value: "filed", label: "Filings" },
  { value: "served", label: "Service events" },
  { value: "received", label: "Correspondence deliveries" },
  { value: "filing_returned", label: "Registry returns" },
  { value: "sworn", label: "Sworn / affirmed" },
  { value: "issued", label: "Issued" },
  { value: "heard", label: "Hearings" },
  { value: "adjourned", label: "Adjournments" },
  { value: "pronounced", label: "Pronouncements" },
  { value: "entered", label: "Entered orders" },
  { value: "amended_orally", label: "Oral amendments" },
  { value: "direction", label: "Court directions" },
  { value: "complied", label: "Compliance / production" },
  { value: "note", label: "Procedural notes" },
];

const CLASS_FILTERS = [
  { value: 1, label: "1. Pleadings and originating documents" },
  { value: 2, label: "2. Applications and hearing arrangements" },
  { value: 3, label: "3. Evidence and discovery" },
  { value: 4, label: "4. Case management, service and registry" },
  { value: 5, label: "5. Written argument and legal authorities" },
  { value: 6, label: "6. Trial and hearing records" },
  { value: 7, label: "7. Decisions, orders and directions" },
  { value: 8, label: "8. Resolution, costs and post-judgment" },
];

/**
 * Two-lane Chronology screen:
 *   - Claim timeline (What happened): factual allegations & party accounts (existing ChronologyPage)
 *   - Court process timeline: filings, amendments, service, correspondence deliveries, hearings & orders
 */
export function CourtChronologyPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const lane = params.get("lane") === "court" ? "court" : "claim";

  const setLane = (nextLane: "claim" | "court") => {
    const next = new URLSearchParams(params);
    if (nextLane === "court") {
      next.set("lane", "court");
      next.delete("event");
    } else {
      next.delete("lane");
    }
    setParams(next, { replace: true });
  };

  return (
    <div className="chr-lane-shell">
      <div className="chr-lane-bar">
        <Segmented
          aria-label="Timeline"
          size="small"
          value={lane}
          onChange={(v) => setLane(v as "claim" | "court")}
          options={[
            { value: "claim", label: "Claim timeline (What happened)" },
            { value: "court", label: "Court process timeline" },
          ]}
        />
        <span className="muted" style={{ fontSize: 12 }}>
          {lane === "court"
            ? "Filings, amendments, service, correspondence deliveries, hearings and orders"
            : "Underlying factual events across claims and party accounts"}
        </span>
      </div>
      <div className="chr-lane-body">
        {lane === "claim" ? <ChronologyPage /> : <CourtProcessTimeline code={code} />}
      </div>
    </div>
  );
}

function CourtProcessTimeline({ code }: { code: string }) {
  const [kind, setKind] = useState("");
  const [homeClass, setHomeClass] = useState<number | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const partyFilter = readPartyFilters(searchParams, "court_");
  const [claimLocalId, setClaimLocalId] = useState<string>("");
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [recordOpen, setRecordOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const onRow = (r: ProceduralEventRow) => ({
    onClick: () => setSelectedId(r.id),
    style: { cursor: "pointer" },
    ...rowMenu.bind(() =>
      courtEventMenu(kit, code, navigate, r, {
        select: setSelectedId,
        filterKind: setKind,
        filterParty: (id) => setSearchParams((current) => writePartyFilters(current, { party_ids: id ? [id] : [], group_ids: [] }, "court_")),
        filterClaim: setClaimLocalId,
        record: () => setRecordOpen(true),
        kinds: EVENT_KIND_FILTERS.map((f) => f.value).filter(Boolean),
      }),
    ),
  });

  const proceedingsQuery = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const parties = useMemo(
    () => proceedingsQuery.data?.find((p) => p.code === code)?.parties ?? [],
    [proceedingsQuery.data, code],
  );
  const groups = useQuery({ queryKey: groupsQueryKey(code), queryFn: () => groupsApi.list(code), enabled: !!code });

  const claimsQuery = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!code,
  });

  const timelineQuery = useQuery({
    queryKey: ["court-timeline", code, kind, homeClass, partyFilter, claimLocalId, order],
    queryFn: () =>
      getCourtTimeline(code, {
        kind: kind || undefined,
        homeClass,
        parties: partyFilter,
        claim: claimLocalId || undefined,
        order,
      }),
    enabled: !!code,
  });

  const items = timelineQuery.data?.items ?? [];
  const selected = items.find((e) => e.id === selectedId) ?? items[0] ?? null;
  const dated = useMemo(() => items.filter((e) => e.event_date), [items]);
  const undated = useMemo(() => items.filter((e) => !e.event_date), [items]);

  const columns: ColumnsType<ProceduralEventRow> = [
    {
      title: "Date",
      key: "date",
      width: 118,
      render: (_, r) => (
        <div className="reg-date-cell">
          <span className="num">{r.event_date ?? "Undated"}</span>
          {r.event_date && <span className="reg-date-kind">{r.certainty_label}</span>}
        </div>
      ),
    },
    {
      title: "Procedural event",
      key: "event",
      render: (_, r) => (
        <div className="reg-title-cell">
          <span className="reg-title-main">{r.title || r.event_kind_label}</span>
          <div className="reg-badges">
            <span className="reg-pill">{r.event_kind_label}</span>
            {r.family_id && r.family_label && (
              <RefLink to={documentsUrl(code, r.family_id)} title="Open in Document register">
                <FileTextOutlined /> {r.family_label}
              </RefLink>
            )}
            {r.source_correspondence && (
              <RefLink to={correspondenceUrl(code, r.source_correspondence.label)} title="Open correspondence">
                <MailOutlined /> <span className="mono">{r.source_correspondence.label}</span>
              </RefLink>
            )}
            {r.recipients.length > 0 && (
              <span className="reg-pill reg-pill-accent">{r.recipients.length} {r.recipients.length === 1 ? "recipient" : "recipients"}</span>
            )}
            {r.claim && (
              <RefLink to={claimUrl(code, r.claim.local_id)} title={r.claim.title}>
                <span className="mono">{r.claim.local_id}</span>
              </RefLink>
            )}
          </div>
        </div>
      ),
    },
    {
      title: "Document type",
      key: "doc_type",
      width: 185,
      render: (_, r) =>
        r.family_doc_type ? (
          <div className="reg-title-cell">
            <span>{r.family_doc_type}</span>
            {r.family_form_number ? <span className="reg-date-kind">Form {r.family_form_number}</span> : null}
          </div>
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      title: "Acting party",
      key: "actor",
      width: 140,
      render: (_, r) => (r.actor_label ? <span>{r.actor_label}</span> : <span className="muted">—</span>),
    },
  ];

  const leftPanel: SidePanel = {
    title: "Court process",
    extra: (
      <Space size={4}>
        <Button size="small" icon={<CalendarOutlined />} onClick={() => setCalendarOpen(true)}>
          Calendar
        </Button>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setRecordOpen(true)}>
          Event
        </Button>
      </Space>
    ),
    content: (
      <>
        <PanelSection title="Event kind">
          {EVENT_KIND_FILTERS.map((f) => (
            <ListRow
              key={f.value || "all"}
              selected={kind === f.value}
              onClick={() => setKind(f.value)}
              title={f.label}
            />
          ))}
        </PanelSection>
        <PanelSection title="Filter">
          <div style={{ display: "grid", gap: 8 }}>
            <Select
              size="small"
              allowClear
              placeholder="BC document class…"
              value={homeClass ?? undefined}
              onChange={(v) => setHomeClass(v ?? null)}
              options={CLASS_FILTERS}
            />
            <PartySelectionSelect
              size="small"
              includeRemoved
              label="Filter by parties or groups"
              placeholder="Filter by parties or groups"
              parties={parties}
              groups={groups.data ?? []}
              value={partyFilter}
              onChange={(value) => setSearchParams((current) => writePartyFilters(current, value, "court_"))}
            />
            <Select
              size="small"
              allowClear
              showSearch
              placeholder="Related claim…"
              value={claimLocalId || undefined}
              onChange={(v) => setClaimLocalId(v ?? "")}
              options={(claimsQuery.data ?? []).map((c) => ({
                value: c.local_id,
                label: `${c.local_id} · ${c.title}`,
              }))}
            />
          </div>
        </PanelSection>
      </>
    ),
  };

  const centrePanel = (
    <div className="reg-centre">
      <Toolbar>
        <strong>
          <ClockCircleOutlined /> Court process timeline
        </strong>
        <span className="muted num">
          {timelineQuery.data
            ? `${timelineQuery.data.dated_count} dated · ${timelineQuery.data.undated_count} undated`
            : ""}
        </span>
        <span className="toolbar-spacer" />
        <Button
          size="small"
          icon={order === "asc" ? <SortAscendingOutlined /> : <SortDescendingOutlined />}
          onClick={() => setOrder((o) => (o === "asc" ? "desc" : "asc"))}
        >
          {order === "asc" ? "Oldest first" : "Newest first"}
        </Button>
      </Toolbar>

      <div className="reg-scroll">
        {timelineQuery.isPending ? (
          <Skeleton active style={{ padding: 16 }} />
        ) : timelineQuery.isError ? (
          <Alert style={{ margin: 16 }} type="error" showIcon title={timelineQuery.error.message} />
        ) : items.length === 0 ? (
          <div style={{ padding: 24 }}>
            <p style={{ marginTop: 0 }}>No procedural events match the current filter.</p>
            <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setRecordOpen(true)}>
              Record court event
            </Button>
          </div>
        ) : (
          <div className="reg-table-wrap">
            {dated.length > 0 && (
              <Table
                size="small"
                pagination={false}
                rowKey="id"
                columns={columns}
                dataSource={dated}
                scroll={{ x: 640 }}
                tableLayout="fixed"
                rowClassName={(r) => (r.id === selected?.id ? "reg-row-selected" : "")}
                onRow={onRow}
              />
            )}
            {undated.length > 0 && (
              <div style={{ marginTop: dated.length > 0 ? 12 : 0 }}>
                <div className="reg-group-head">
                  Undated procedural events ({undated.length})
                </div>
                <Table
                  size="small"
                  pagination={false}
                  showHeader={dated.length === 0}
                  rowKey="id"
                  columns={columns}
                  dataSource={undated}
                  scroll={{ x: 640 }}
                tableLayout="fixed"
                  rowClassName={(r) => (r.id === selected?.id ? "reg-row-selected" : "")}
                  onRow={onRow}
                />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );

  const rightPanel: SidePanel = {
    title: selected ? selected.title || selected.event_kind_label : "Event details",
    content: !selected ? (
      <div className="reg-detail-pad muted">Select a procedural event to inspect its details and links.</div>
    ) : (
      <div className="reg-detail-pad">
        <PropertyList labelWidth={96}>
          <Prop label="Event kind">{selected.event_kind_label}</Prop>
          <Prop label="Date">
            <span className="num">{selected.event_date ?? "Undated"}</span> ({selected.certainty_label})
          </Prop>
          {selected.actor_label && <Prop label="Acting party">{selected.actor_label}</Prop>}
          {selected.family_id && selected.family_label && (
            <Prop label="Document">
              <RefLink to={documentsUrl(code, selected.family_id)}>{selected.family_label}</RefLink>
              {selected.version_number ? <span className="muted"> (v{selected.version_number})</span> : null}
            </Prop>
          )}
          {selected.evidence?.label && (
            <Prop label="Source file">
              <RefLink to={readerUrl(code, selected.evidence.label, selected.evidence.version, 1)}>
                <span className="mono">{selected.evidence.label}</span>
              </RefLink>
            </Prop>
          )}
          {selected.source_correspondence && (
            <Prop label="Correspondence">
              <RefLink to={correspondenceUrl(code, selected.source_correspondence.label)}>
                <span className="mono">{selected.source_correspondence.label}</span>
              </RefLink>{" "}
              <span className="muted">{selected.source_correspondence.title}</span>
            </Prop>
          )}
          {selected.claim && (
            <Prop label="Claim">
              <RefLink to={claimUrl(code, selected.claim.local_id)}>
                <span className="mono">{selected.claim.local_id}</span> · {selected.claim.title}
              </RefLink>
            </Prop>
          )}
          {selected.notes && <Prop label="Notes">{selected.notes}</Prop>}
        </PropertyList>

        {selected.recipients.length > 0 && (
          <PanelSection title="Service recipients" count={selected.recipients.length}>
            <ul className="reg-recip-list" style={{ paddingLeft: 16, margin: 0 }}>
              {selected.recipients.map((rec) => (
                <li key={rec.id} style={{ marginBottom: 4 }}>
                  <strong>{rec.recipient_name || "Recipient"}</strong> — {rec.method_label}
                  {rec.served_on ? ` on ${rec.served_on}` : ""}
                  {rec.acknowledged ? " · acknowledged" : ""}
                  {rec.notes ? <div className="muted">{rec.notes}</div> : null}
                </li>
              ))}
            </ul>
          </PanelSection>
        )}
      </div>
    ),
  };

  return (
    <>
      <Workspace
        id="court-timeline"
        left={leftPanel}
        right={rightPanel}
        limits={{ left: { def: 236, min: 190, max: 360 }, right: { def: 360, min: 260, max: 600 } }}
      >
        {centrePanel}
      </Workspace>
      {rowMenu.menu}
      <RecordEventModal
        code={code}
        open={recordOpen}
        onClose={() => setRecordOpen(false)}
        parties={parties}
      />
      <CourtCalendarModal code={code} open={calendarOpen} onClose={() => setCalendarOpen(false)} />
    </>
  );
}
