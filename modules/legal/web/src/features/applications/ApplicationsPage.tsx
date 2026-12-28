import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { CalendarOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { applicationsUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { rowKeys, useListSearch, useWidth } from "../register/courtList";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { useMenuKit } from "../claims/menuKit";
import { getApplication, listApplications, updateApplication } from "./api";
import { applicationRowMenu } from "./applicationMenus";
import { ApplicationPanel } from "./ApplicationPanel";
import { formatHearingTime } from "./hearingTime";
import { OrderRequirements } from "./OrderRequirements";
import { PositionsPanel } from "./PositionsPanel";
import { RequirementPanel } from "./RequirementPanel";
import { requirementUrl, useRequirements } from "./useRequirements";
import { STEP_COUNT, stepOf } from "./steps";
import { StartApplicationModal } from "./StartApplicationModal";
import { CourtCalendarModal } from "../calendar/CourtCalendarModal";
import {
  APPLICATION_STATUS_OPTIONS,
  ROUTE_OPTIONS,
  labelFor,
  type ApplicationSummary,
} from "./types";
import "./applications.css";
import "./requirements.css";

const LIST = "applications";
const STATUS_TABS = [
  { key: "all", label: "All" },
  { key: "preparing", label: "Preparing" },
  { key: "served", label: "Served" },
  { key: "set", label: "Set" },
  { key: "heard", label: "Heard" },
  { key: "decided", label: "Decided" },
  { key: "adjourned", label: "Adjourned" },
  { key: "resolved", label: "Resolved" },
];

/** Court case → Applications: every application with its step, and the chosen one's details beside the list. */
export function ApplicationsPage() {
  const { code = "", appId: appIdParam } = useParams();
  const navigate = useNavigate();

  const [routeFilter, setRouteFilter] = useListSetting<string>("ApplicationsPage:routeFilter", "all");
  const [statusFilter, setStatusFilter] = useListSetting<string>("ApplicationsPage:statusFilter", "all");
  const [startOpen, setStartOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);

  const [search, setSearch] = useListSearch(LIST);
  const [rightTab, setRightTab] = useState("application");
  const [positionFor, setPositionFor] = useState<number | null>(null);
  const [reveal, setReveal] = useState(0);
  const [watch, width] = useWidth();

  const selectedId = appIdParam ? Number(appIdParam) : null;
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const setAppStatus = async (appId: number, status: string) => {
    try {
      await updateApplication(code, appId, { status });
      await qc.invalidateQueries({ queryKey: ["applications", code] });
      await qc.invalidateQueries({ queryKey: ["application", code, appId] });
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Could not update status.");
    }
  };

  const proceedingsQuery = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
  });
  const parties = useMemo(
    () => proceedingsQuery.data?.find((p) => p.code === code)?.parties ?? [],
    [proceedingsQuery.data, code],
  );

  const listQuery = useQuery({
    queryKey: ["applications", code],
    queryFn: () => listApplications(code),
    enabled: Boolean(code),
  });

  const allApps: ApplicationSummary[] = listQuery.data?.applications ?? [];

  const matchingApps = useMemo(() => {
    return allApps.filter((a) => {
      if (routeFilter !== "all" && a.route !== routeFilter) return false;
      if (statusFilter !== "all" && a.status !== statusFilter) return false;
      return true;
    });
  }, [allApps, routeFilter, statusFilter]);

  const tools = useListTools(matchingApps, {
    Application: a => a.title, "Asked by": a => a.applicant?.name ?? a.applicant_name, Hearing: a => a.next_hearing_date,
    Step: a => a.status_label, Route: a => a.route_label, Hearings: a => a.hearing_count,
  }, LIST);
  const filteredApps = tools.rows;
  // ?term=<id> opens that requirement in its own tab. A finding or ruling is no requirement; it opens in the result.
  const [params] = useSearchParams();
  const termId = Number(params.get("term")) || null;
  // Without an application in the address, a requirement stands alone: its order was made without one.
  const activeAppId =
    selectedId && Number.isFinite(selectedId)
      ? selectedId
      : termId ? null : filteredApps[0]?.id ?? null;
  const orders = useRequirements(code, { parties, applicationId: activeAppId });
  const requirement = orders.every.find((r) => r.id === termId && (r.application?.id ?? null) === activeAppId);
  // A link that names only the requirement (from the Inbox) opens it beside its application.
  const elsewhere = requirement || appIdParam ? undefined : orders.every.find((r) => r.id === termId);
  const lost = termId !== null && orders.data !== undefined && !requirement && !elsewhere;
  const requirementId = requirement?.id ?? null;
  useEffect(() => {
    setRightTab((tab) => (requirementId ? "requirement" : tab === "requirement" ? "application" : tab));
  }, [requirementId]);
  const pinned = selectedId && !filteredApps.some(app => app.id === selectedId)
    ? allApps.find(app => app.id === selectedId) : undefined;
  const visibleApps = pinned ? [pinned, ...filteredApps] : filteredApps;
  function clearFilters() {
    setRouteFilter("all");
    setStatusFilter("all");
    tools.clearFilters();
  }

  useEffect(() => {
    if (elsewhere) navigate(requirementUrl(code, elsewhere), { replace: true });
  }, [elsewhere, code, navigate]);

  useEffect(() => {
    if (!appIdParam && (!termId || lost) && filteredApps.length > 0 && code) {
      navigate(applicationsUrl(code, filteredApps[0].id), { replace: true });
    }
  }, [appIdParam, termId, lost, filteredApps, code, navigate]);

  const detailQuery = useQuery({
    queryKey: ["application", code, activeAppId],
    queryFn: () => getApplication(code, activeAppId!),
    enabled: Boolean(code && activeAppId),
  });

  const select = (id: number) => {
    setReveal((n) => n + 1);
    navigate(applicationsUrl(code, id));
  };
  const openPosition = (requestId: number) => {
    setPositionFor(requestId);
    setRightTab("positions");
  };
  const application = detailQuery.data;
  const ofRoute = allApps.filter((a) => routeFilter === "all" || a.route === routeFilter);
  const filtered = routeFilter !== "all" || statusFilter !== "all" || tools.active;

  const showBy = !width || width >= 600;
  const columns: ColumnsType<ApplicationSummary> = [
    {
      title: tools.heading("Application"), key: "title",
      render: (_, a) => (
        <div className="cell2">
          <span className="cell2-main">{a.title}</span>
          <span className="cell2-sub">
            <span>{labelFor(ROUTE_OPTIONS, a.route, a.route_label)}</span>
            {!!a.request_count && <span>{a.request_count} {a.request_count === 1 ? "order" : "orders"} asked for</span>}
          </span>
        </div>
      ),
    },
    ...(showBy ? [{
      title: tools.heading("Asked by"), key: "by", width: 110,
      render: (_: unknown, a: ApplicationSummary) => a.applicant?.short_name || a.applicant?.name || a.applicant_name || <span className="muted">—</span>,
    }] : []),
    {
      title: tools.heading("Hearing"), key: "hearing", width: showBy ? 158 : 116,
      render: (_, a) => (
        <div className="cell2">
          <span className="cell2-plain num">{formatHearingTime(a.next_hearing_date) || formatDate(a.next_hearing_date, a.hearing_count ? "None ahead" : "None set")}</span>
          {!!a.hearing_count && <span className="cell2-sub">{a.hearing_count} {a.hearing_count === 1 ? "hearing" : "hearings"}</span>}
        </div>
      ),
    },
    {
      title: tools.heading("Step"), key: "step", width: showBy ? 186 : 136,
      render: (_, a) => {
        const step = stepOf(a.status);
        return (
          <div className="apps-step">
            <span><StatusChip tone={step.tone}>{labelFor(APPLICATION_STATUS_OPTIONS, a.status, a.status_label)}</StatusChip></span>
            {step.done > 0 && (
              <span className="apps-step-bar" aria-hidden>
                {Array.from({ length: STEP_COUNT }, (_x, i) => <i key={i} className={i < step.done ? "is-done" : undefined} />)}
              </span>
            )}
          </div>
        );
      },
    },
  ];

  const requirementTab = requirement && orders.data ? [{
    key: "requirement", label: "Requirement",
    children: <RequirementPanel key={requirement.id} code={code} requirement={requirement} all={orders.data.requirements}
      today={orders.data.today} act={orders.act} busy={orders.busy} />,
  }] : [];
  // Keyed by id, so half-filled forms of one application never carry over to the next.
  const rightPanel: SidePanel = application && activeAppId ? {
    label: "Application details",
    activeTab: rightTab,
    onTabChange: setRightTab,
    menu: requirement && rightTab === "requirement" ? orders.menuFor(requirement) : undefined,
    tabs: [
      {
        key: "application", label: "Application",
        children: <ApplicationPanel key={application.id} code={code} application={application} parties={parties} onPosition={openPosition}
          onRecorded={() => setRightTab("application")} />,
      },
      {
        key: "positions", label: "Positions",
        children: <PositionsPanel key={application.id} code={code} application={application} parties={parties}
          openFor={positionFor} setOpenFor={setPositionFor} />,
      },
      ...requirementTab,
    ],
  } : requirement && !activeAppId ? {
    label: "Requirement details", activeTab: "requirement", onTabChange: setRightTab, menu: orders.menuFor(requirement), tabs: requirementTab,
  } : {
    title: "Application",
    label: "Application details",
    content: !activeAppId ? <p className="court-note">Choose an application to see its orders asked for, hearings, papers and result.</p>
      : detailQuery.isError ? <Alert className="court-pad" type="error" title={detailQuery.error.message} showIcon />
        : <Skeleton active className="court-pad" />,
  };

  return (
    <>
      <Workspace
        id="applications-list"
        right={rightPanel}
        reveal={{ right: reveal }}
        limits={{ right: { def: 400, min: 320, max: 760 } }}
      >
        <PageHeader title="Applications" sub="Requests to the judge before trial" actions={<>
          <Button icon={<CalendarOutlined aria-hidden />} onClick={() => setCalendarOpen(true)}>Calendar</Button>
          <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setStartOpen(true)}>Start application</Button>
        </>} />
        <PageTabs>
          <ViewTabs label="Filter by status" controls="applications-list" active={statusFilter} onSelect={setStatusFilter}
            tabs={STATUS_TABS.map((t) => ({
              ...t, count: listQuery.data ? ofRoute.filter((a) => t.key === "all" || a.status === t.key).length : undefined,
            }))} />
        </PageTabs>
        <div className="court-page">
          <FilterBar label="Application filters"
            search={{ value: search, onChange: setSearch, label: "Search applications", placeholder: "Title or party" }}
            fields={[{
              key: "route", label: "Route", section: "Route", multiple: false,
              options: ROUTE_OPTIONS.map((o) => ({ ...o, count: allApps.filter((a) => a.route === o.value).length })),
            }]}
            value={{ route: routeFilter === "all" ? [] : [routeFilter] }}
            onChange={(next) => setRouteFilter(next.route?.[0] ?? "all")}
            onClearAll={() => {
              setRouteFilter("all");
              tools.clearFilters();
            }}
            trailing={tools.controls} />
          {pinned && (
            <div className="court-hidden" role="status">
              <span>{pinned.title} is shown outside the current filters.</span>
              <Button type="link" size="small" onClick={clearFilters}>Clear filters</Button>
            </div>
          )}
          <div className="court-list" id="applications-list" ref={watch} data-court-list role="region" aria-label="Applications">
            {listQuery.isPending ? <Skeleton active className="court-pad" /> : listQuery.isError ? (
              <Alert className="court-pad" type="error" title={listQuery.error.message} showIcon />
            ) : visibleApps.length === 0 ? (
              filtered && allApps.length > 0 ? (
                <EmptyState title="No applications match these filters" actions={<Button onClick={clearFilters}>Clear filters</Button>} />
              ) : (
                <EmptyState title="No applications yet"
                  actions={<Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => setStartOpen(true)}>Start application</Button>}>
                  Start an application, summary trial or petition to follow its orders asked for, papers, hearings and result.
                </EmptyState>
              )
            ) : (
              <Table<ApplicationSummary> size="small" pagination={false} rowKey="id" columns={columns} dataSource={visibleApps} tableLayout="fixed"
                rowClassName={(a) => (a.id === activeAppId ? "is-selected" : "")}
                onRow={(a) => {
                  const menu = rowMenu.bind(() => applicationRowMenu(kit, code, navigate, a, (st) => setAppStatus(a.id, st)));
                  return {
                    ...menu, ...rowKeys(() => select(a.id), menu.onKeyDown),
                    onClick: () => select(a.id), "aria-selected": a.id === activeAppId,
                  };
                }} />
            )}
            {!listQuery.isPending && !listQuery.isError && (
              <OrderRequirements code={code} data={orders.data} error={orders.query.error} onRetry={() => void orders.query.refetch()}
                selectedId={requirementId} onAdd={orders.add} onFind={orders.find} reading={orders.reading} suggestions={orders.suggestions} menuFor={orders.menuFor} filtered={filtered} wide={showBy}
                onSelect={(r) => { setReveal((n) => n + 1); setRightTab("requirement"); navigate(requirementUrl(code, r)); }} />
            )}
          </div>
        </div>
      </Workspace>
      {rowMenu.menu}
      {orders.windows}

      <StartApplicationModal
        code={code}
        open={startOpen}
        onClose={() => setStartOpen(false)}
        parties={parties}
        onCreated={(created) => navigate(applicationsUrl(code, created.id))}
      />
      <CourtCalendarModal code={code} open={calendarOpen} onClose={() => setCalendarOpen(false)} />
    </>
  );
}
