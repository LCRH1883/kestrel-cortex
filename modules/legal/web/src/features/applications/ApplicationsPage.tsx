import { CalendarOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Skeleton, Space } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { applicationsUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import { Workspace, type SidePanel } from "@caseorg/ui/shell/Workspace";
import { useMenuKit } from "../claims/menuKit";
import { getApplication, listApplications, updateApplication } from "./api";
import { applicationRowMenu } from "./applicationMenus";
import { ApplicationCard } from "./ApplicationCard";
import { StartApplicationModal } from "./StartApplicationModal";
import { CourtCalendarModal } from "../calendar/CourtCalendarModal";
import {
  APPLICATION_STATUS_OPTIONS,
  ROUTE_OPTIONS,
  labelFor,
  type ApplicationSummary,
} from "./types";
import "./applications.css";

const STATUS_FILTER_PILLS = [
  { value: "all", label: "All" },
  { value: "preparing", label: "Preparing" },
  { value: "served", label: "Served" },
  { value: "set", label: "Set" },
  { value: "heard", label: "Heard" },
  { value: "decided", label: "Decided" },
  { value: "adjourned", label: "Adjourned" },
  { value: "resolved", label: "Resolved" },
] as const;

export function ApplicationsPage() {
  const { code = "", appId: appIdParam } = useParams();
  const navigate = useNavigate();

  const [routeFilter, setRouteFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [startOpen, setStartOpen] = useState(false);
  const [calendarOpen, setCalendarOpen] = useState(false);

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

  const filteredApps = useMemo(() => {
    return allApps.filter((a) => {
      if (routeFilter !== "all" && a.route !== routeFilter) return false;
      if (statusFilter !== "all" && a.status !== statusFilter) return false;
      return true;
    });
  }, [allApps, routeFilter, statusFilter]);

  const activeAppId =
    selectedId && Number.isFinite(selectedId)
      ? selectedId
      : filteredApps[0]?.id ?? allApps[0]?.id ?? null;

  useEffect(() => {
    if (!appIdParam && filteredApps.length > 0 && code) {
      navigate(applicationsUrl(code, filteredApps[0].id), { replace: true });
    }
  }, [appIdParam, filteredApps, code, navigate]);

  const detailQuery = useQuery({
    queryKey: ["application", code, activeAppId],
    queryFn: () => getApplication(code, activeAppId!),
    enabled: Boolean(code && activeAppId),
  });

  const leftPanel: SidePanel = {
    title: "Applications",
    extra: (
      <Space size={4}>
        <Button size="small" icon={<CalendarOutlined />} onClick={() => setCalendarOpen(true)}>
          Calendar
        </Button>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setStartOpen(true)}>
          Start application
        </Button>
      </Space>
    ),
    content: (
      <>
        <PanelSection title="Route" defaultOpen={false}>
          <div className="apps-filter-row" role="group" aria-label="Filter by route">
            <button
              type="button"
              className="apps-filter-pill"
              aria-pressed={routeFilter === "all"}
              onClick={() => setRouteFilter("all")}
            >
              All
            </button>
            {ROUTE_OPTIONS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className="apps-filter-pill"
                aria-pressed={routeFilter === opt.value}
                onClick={() => setRouteFilter(routeFilter === opt.value ? "all" : opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </PanelSection>

        <PanelSection title="Status">
          <div className="apps-filter-row" role="group" aria-label="Filter by status">
            {STATUS_FILTER_PILLS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                className="apps-filter-pill"
                aria-pressed={statusFilter === opt.value}
                onClick={() => setStatusFilter(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </PanelSection>

        <PanelSection title="Applications" count={filteredApps.length}>
          {listQuery.isPending ? (
            <div style={{ padding: "8px 4px" }}>
              <Skeleton active paragraph={{ rows: 4 }} title={false} />
            </div>
          ) : listQuery.isError ? (
            <Alert
              type="error"
              title={listQuery.error instanceof Error ? listQuery.error.message : "Failed to load applications."}
              showIcon
            />
          ) : filteredApps.length === 0 ? (
            <div className="apps-empty" style={{ padding: "12px 4px" }}>
              {allApps.length === 0
                ? "No applications yet."
                : "No applications match the active filters."}
            </div>
          ) : (
            filteredApps.map((app) => {
              const reqCount = app.request_count ?? 0;
              const hrgCount = app.hearing_count ?? 0;
              return (
                <ListRow
                  key={app.id}
                  selected={activeAppId === app.id}
                  onClick={() => navigate(applicationsUrl(code, app.id))}
                  {...rowMenu.bind(() =>
                    applicationRowMenu(kit, code, navigate, app, (st) => setAppStatus(app.id, st)),
                  )}
                  title={app.title}
                  trailing={
                    hrgCount > 0 ? (
                      <span className="num muted" title={`${reqCount} order(s) sought · ${hrgCount} hearing(s)`}>
                        {hrgCount} {hrgCount === 1 ? "hearing" : "hearings"}
                      </span>
                    ) : undefined
                  }
                  secondary={
                    <span className="apps-list-meta">
                      <span className="apps-pill apps-pill-accent">
                        {labelFor(ROUTE_OPTIONS, app.route, app.route_label)}
                      </span>
                      <span className="apps-pill">
                        {labelFor(APPLICATION_STATUS_OPTIONS, app.status, app.status_label)}
                      </span>
                    </span>
                  }
                />
              );
            })
          )}
        </PanelSection>
      </>
    ),
  };

  let centreContent: React.ReactNode;
  if (!activeAppId) {
    centreContent = (
      <div className="apps-centre">
        <div className="apps-empty">
          <p style={{ marginBottom: 12 }}>
            No application selected. Start an interlocutory application, summary trial, or petition to track relief requests, materials, hearings, and orders.
          </p>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setStartOpen(true)}>
            Start application
          </Button>
        </div>
      </div>
    );
  } else if (detailQuery.isPending) {
    centreContent = (
      <div className="apps-centre" style={{ padding: 20 }}>
        <Skeleton active paragraph={{ rows: 8 }} />
      </div>
    );
  } else if (detailQuery.isError) {
    centreContent = (
      <div className="apps-centre" style={{ padding: 20 }}>
        <Alert
          type="error"
          title={detailQuery.error instanceof Error ? detailQuery.error.message : "Failed to load application."}
          showIcon
        />
      </div>
    );
  } else if (detailQuery.data) {
    // Keyed by id so half-filled forms and the open tab of one application never carry over to the next.
    centreContent = (
      <ApplicationCard key={detailQuery.data.id} code={code} application={detailQuery.data} parties={parties} />
    );
  }

  return (
    <>
      <Workspace
        id="applications"
        left={leftPanel}
        limits={{ left: { def: 310, min: 240, max: 440 } }}
      >
        {centreContent}
      </Workspace>
      {rowMenu.menu}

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
