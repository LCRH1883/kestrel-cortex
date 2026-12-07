import {
  CheckOutlined,
  ClockCircleOutlined,
  HistoryOutlined,
  LinkOutlined,
  UndoOutlined,
} from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Skeleton } from "antd";
import { useMemo, useState } from "react";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../claims/menuKit";
import { listReviewQueue, resolveReviewQueueItem } from "./api";
import { reviewItemMenu } from "./registerMenus";
import type { ReviewQueueCategory, ReviewQueueItem, ReviewQueueStatus } from "./types";

type StatusFilter = "open" | "all" | Exclude<ReviewQueueStatus, "open">;

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: "open", label: "Open" },
  { key: "all", label: "All" },
  { key: "confirmed", label: "Confirmed" },
  { key: "relinked", label: "Relinked" },
  { key: "retained_historical", label: "Historical" },
  { key: "deferred", label: "Deferred" },
];

const STATUS_META: Record<ReviewQueueStatus, { label: string; pillClass: string }> = {
  open: { label: "Open", pillClass: "reg-pill-warn" },
  confirmed: { label: "Confirmed", pillClass: "reg-pill-ok" },
  relinked: { label: "Relinked", pillClass: "reg-pill-accent" },
  retained_historical: { label: "Historical", pillClass: "reg-pill-purple" },
  deferred: { label: "Deferred", pillClass: "reg-pill-muted" },
};

const CATEGORY_LABELS: Record<ReviewQueueCategory, string> = {
  allegation: "Allegation",
  response: "Response",
  draft: "Draft",
  application: "Application",
  binder: "Binder",
  task: "Task",
  undated: "Undated",
  oral_amendment: "Oral amendment",
};

const CATEGORIES: ReviewQueueCategory[] = [
  "allegation",
  "response",
  "draft",
  "application",
  "binder",
  "task",
  "undated",
  "oral_amendment",
];

interface Props {
  code: string;
  onOpenFamily: (familyId: number) => void;
}

function formatDate(iso: string | null): string {
  if (!iso) return "";
  return iso.length >= 10 ? iso.slice(0, 10) : iso;
}

export function ReviewQueuePanel({ code, onOpenFamily }: Props) {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("open");
  const [categoryFilter, setCategoryFilter] = useState<ReviewQueueCategory | null>(null);
  const [notes, setNotes] = useState<Record<number, string>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  // Filter on the server so the category counts match the chosen status.
  const apiStatus = statusFilter;

  const queueQuery = useQuery({
    queryKey: ["review-queue", code, apiStatus, categoryFilter],
    queryFn: () =>
      listReviewQueue(code, {
        status: apiStatus,
        category: categoryFilter,
      }),
    enabled: !!code,
  });

  const counts = queueQuery.data?.counts;
  const visibleItems = useMemo(() => {
    const raw = queueQuery.data?.items ?? [];
    if (statusFilter === "all") return raw;
    return raw.filter((item) => item.status === statusFilter);
  }, [queueQuery.data, statusFilter]);

  function statusCount(key: StatusFilter): number | null {
    if (!counts) return null;
    if (key === "all") {
      return counts.open + counts.confirmed + counts.relinked + counts.retained_historical + counts.deferred;
    }
    return counts[key];
  }

  async function handleResolve(item: ReviewQueueItem, nextStatus: ReviewQueueStatus) {
    setError(null);
    setBusyId(item.id);
    try {
      const note = notes[item.id] ?? item.resolution_note ?? "";
      await resolveReviewQueueItem(code, item.id, {
        status: nextStatus,
        resolution_note: note.trim() || undefined,
      });
      queryClient.invalidateQueries({ queryKey: ["review-queue", code] });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="reg-centre">
      <Toolbar>
        <strong style={{ whiteSpace: "nowrap" }}>Review queue</strong>
        <span className="muted num" style={{ whiteSpace: "nowrap" }}>
          {counts ? `${counts.open} open · ${visibleItems.length} shown` : ""}
        </span>
        <span className="toolbar-spacer" />
      </Toolbar>

      <div className="rq-filter-bar">
        <div className="rq-pill-group">
          <span className="rq-pill-label">Status</span>
          {STATUS_FILTERS.map((s) => {
            const c = statusCount(s.key);
            return (
              <button
                key={s.key}
                type="button"
                className={`rq-filter-btn${statusFilter === s.key ? " is-active" : ""}`}
                onClick={() => setStatusFilter(s.key)}
              >
                <span>{s.label}</span>
                {c !== null && <span className="num muted">{c}</span>}
              </button>
            );
          })}
        </div>

        <div className="rq-pill-group">
          <span className="rq-pill-label">Category</span>
          <button
            type="button"
            className={`rq-filter-btn${categoryFilter === null ? " is-active" : ""}`}
            onClick={() => setCategoryFilter(null)}
          >
            All
          </button>
          {CATEGORIES.map((cat) => {
            const catCount = counts?.by_category?.[cat] ?? 0;
            return (
              <button
                key={cat}
                type="button"
                className={`rq-filter-btn${categoryFilter === cat ? " is-active" : ""}`}
                onClick={() => setCategoryFilter(categoryFilter === cat ? null : cat)}
              >
                <span>{CATEGORY_LABELS[cat]}</span>
                {catCount > 0 && <span className="num muted">{catCount}</span>}
              </button>
            );
          })}
        </div>
      </div>

      {error && <Alert type="error" showIcon title={error} style={{ margin: "10px 14px 0" }} />}

      <div className="reg-scroll">
        {queueQuery.isPending ? (
          <Skeleton active style={{ padding: 16 }} />
        ) : queueQuery.isError ? (
          <Alert style={{ margin: 16 }} type="error" showIcon title={queueQuery.error.message} />
        ) : visibleItems.length === 0 ? (
          <div style={{ padding: 24 }} className="muted">
            No review queue items match the current filter.
          </div>
        ) : (
          <div className="rq-list">
            {visibleItems.map((item) => {
              const st = STATUS_META[item.status] ?? { label: item.status, pillClass: "" };
              const catLabel = CATEGORY_LABELS[item.category] ?? item.category;
              const isBusy = busyId === item.id;
              const noteValue = notes[item.id] ?? item.resolution_note ?? "";

              return (
                <div
                  key={item.id}
                  className="rq-row"
                  {...rowMenu.bind(() =>
                    reviewItemMenu(kit, item, {
                      openFamily: onOpenFamily,
                      resolve: (st) => handleResolve(item, st),
                      busy: busyId === item.id,
                    }),
                  )}
                >
                  <div className="rq-row-main">
                    <div className="rq-row-meta">
                      <span className="reg-pill">{catLabel}</span>
                      <span className={`reg-pill ${st.pillClass}`}>{st.label}</span>
                      {item.family_id && (
                        <button
                          type="button"
                          className="rq-family-link"
                          onClick={() => onOpenFamily(item.family_id!)}
                        >
                          {item.family_label || `Document #${item.family_id}`}
                        </button>
                      )}
                      <span className="muted num">{formatDate(item.created_at)}</span>
                      {item.resolved_at && (
                        <span className="muted num">· resolved {formatDate(item.resolved_at)}</span>
                      )}
                    </div>
                    <div className="rq-row-title">{item.title}</div>
                    {item.detail && <div className="rq-row-detail">{item.detail}</div>}
                    {item.status !== "open" && item.resolution_note && (
                      <div className="muted" style={{ fontSize: 12 }}>
                        Note: {item.resolution_note}
                      </div>
                    )}
                  </div>

                  <div className="rq-row-actions">
                    <Input
                      size="small"
                      placeholder="Quick resolution note…"
                      value={noteValue}
                      onChange={(e) => setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      disabled={isBusy}
                    />
                    <div className="rq-action-btns">
                      {item.status === "open" ? (
                        <>
                          <Button
                            size="small"
                            type="primary"
                            icon={<CheckOutlined />}
                            loading={isBusy}
                            onClick={() => handleResolve(item, "confirmed")}
                          >
                            Confirm
                          </Button>
                          <Button
                            size="small"
                            icon={<LinkOutlined />}
                            loading={isBusy}
                            onClick={() => handleResolve(item, "relinked")}
                          >
                            Relink
                          </Button>
                          <Button
                            size="small"
                            icon={<HistoryOutlined />}
                            loading={isBusy}
                            onClick={() => handleResolve(item, "retained_historical")}
                          >
                            Keep for history
                          </Button>
                          <Button
                            size="small"
                            icon={<ClockCircleOutlined />}
                            loading={isBusy}
                            onClick={() => handleResolve(item, "deferred")}
                          >
                            Defer
                          </Button>
                        </>
                      ) : (
                        <Button
                          size="small"
                          icon={<UndoOutlined />}
                          loading={isBusy}
                          onClick={() => handleResolve(item, "open")}
                        >
                          Reopen
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
      {rowMenu.menu}
    </div>
  );
}
