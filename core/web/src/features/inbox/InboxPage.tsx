import { InboxOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Checkbox, Dropdown, Empty, Input, Select, Table, Tooltip } from "antd";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { FlagBadges } from "../evidence/FlagBadges";
import { bytes, kindLabel, shortDate } from "../evidence/kinds";
import { StatusDot } from "../evidence/StatusDot";
import "../evidence/dense.css";
import { AssignForm } from "./AssignForm";
import { useInboxRowMenu } from "./inboxMenus";
import { ProcessingTable } from "./ProcessingTable";
import { ReviewPanel } from "./ReviewPanel";
import { INTAKE_STATUS, JOB_STATUS, METHODS, type InboxResponse, type InboxRow, type IntakeStatus } from "./types";
import { formatDate } from "@caseorg/ui/time/zoneTime";

const KINDS = [
  { value: "pdf", label: "PDF" },
  { value: "docx", label: "Word" },
  { value: "html", label: "HTML" },
  { value: "markdown", label: "Markdown" },
  { value: "image", label: "Image" },
  { value: "email", label: "Email" },
  { value: "mailbox", label: "Mailbox" },
  { value: "other", label: "Other" },
];

const AGES = [
  { value: "1d", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "older30", label: "Older than 30 days" },
];

const CHECKS = [
  { key: "no_case", label: "No proceeding yet" },
  { key: "needs_privilege_review", label: "Needs privilege review" },
  { key: "duplicates", label: "Duplicate candidates" },
] as const;

type CheckKey = (typeof CHECKS)[number]["key"];

/** Queues on the left: a review status, failed processing, or everything. */
type Queue = "all" | IntakeStatus | "failed";

const QUEUES: { value: Queue; label: string }[] = [
  { value: "all", label: "All items" },
  { value: "unreviewed", label: "Not reviewed" },
  { value: "in_review", label: "In review" },
  { value: "deferred", label: "Set aside for later" },
  { value: "out_of_scope", label: "Out of scope (kept)" },
  { value: "classified", label: "Sorted" },
  { value: "failed", label: "Failed processing" },
];

interface Filters {
  source?: string;
  received_from: string;
  batch?: number;
  age?: string;
  kind?: string;
  q: string;
  checks: CheckKey[];
}

function ReviewStatus({ s }: { s: IntakeStatus }) {
  const def = INTAKE_STATUS.find((x) => x.value === s);
  return <StatusDot tone={def?.tone ?? "neutral"}>{def?.label ?? s}</StatusDot>;
}

function JobState({ row }: { row: InboxRow }) {
  if (!row.processing) return <span className="muted">None</span>;
  const s = JOB_STATUS.find((x) => x.value === row.processing!.status);
  return (
    <Tooltip title={row.processing.error || undefined}>
      <StatusDot tone={s?.tone ?? "neutral"}>{s?.label ?? row.processing.status_label}</StatusDot>
    </Tooltip>
  );
}

const approvedCodes = (r: InboxRow) => r.proceedings.filter((g) => g.status === "approved");
/** The item in one proceeding's evidence register (the proceeding itself when there is no label yet). */
const inProceeding = (code: string, label: string) => (label ? evidenceUrl(code, label) : `/c/${code}`);

/** Evidence inbox: queues and filters (left) · item table (centre) · triage form (right). */
export function InboxPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "processing" ? "processing" : "inbox";
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [queue, setQueue] = useState<Queue>("all");
  const [filters, setFilters] = useState<Filters>({ received_from: "", q: "", checks: [] });
  const [checked, setChecked] = useState<number[]>([]);
  const [openId, setOpenId] = useState<number | null>(null);
  const tableRef = useRef<HTMLDivElement>(null);

  const query = useMemo(() => {
    const p = new URLSearchParams();
    if (queue === "failed") p.set("has_failed_jobs", "1");
    else if (queue !== "all") p.set("status", queue);
    if (filters.source) p.set("source", filters.source);
    if (filters.received_from.trim()) p.set("received_from", filters.received_from.trim());
    if (filters.batch) p.set("batch", String(filters.batch));
    if (filters.age) p.set("age", filters.age);
    if (filters.kind) p.set("kind", filters.kind);
    if (filters.q.trim()) p.set("q", filters.q.trim());
    for (const c of filters.checks) p.set(c, "1");
    return p.toString();
  }, [queue, filters]);

  const inbox = useQuery({
    queryKey: ["inbox", query],
    queryFn: () => api<InboxResponse>(`inbox?${query}`),
    refetchInterval: (q) =>
      q.state.data?.results.some((r) => ["queued", "running"].includes(r.processing?.status ?? "")) ? 3000 : false,
  });
  // Count for the "Failed processing" queue (the server filters these after listing).
  const failed = useQuery({
    queryKey: ["inbox", "has_failed_jobs=1"],
    queryFn: () => api<InboxResponse>("inbox?has_failed_jobs=1"),
    enabled: tab === "inbox",
  });

  const setStatus = useMutation({
    mutationFn: ({ ids, status }: { ids: number[]; status: IntakeStatus }) =>
      api("inbox/bulk", { method: "POST", body: JSON.stringify({ ids, action: "status", status }) }),
    onSuccess: () => {
      message.success("Status updated");
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const rowMenu = useInboxRowMenu({
    checked,
    setChecked,
    openRow: setOpenId,
    setStatus: (ids, status) => setStatus.mutate({ ids, status }),
    inProceeding,
  });

  const data = inbox.data;
  const rows = useMemo(() => data?.results ?? [], [data]);
  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }));
  const counts = data?.status_counts;
  const queueCount = (q: Queue): number | undefined => {
    if (q === "failed") return failed.data?.total;
    if (!counts) return undefined;
    if (q === "all") return Object.values(counts).reduce((a, b) => a + b, 0);
    return counts[q] ?? 0;
  };

  const open = rows.find((r) => r.id === openId) ?? (checked.length === 1 ? rows.find((r) => r.id === checked[0]) : undefined);
  const bulk = checked.length > 1;
  const statusMenu = INTAKE_STATUS.filter((s) => s.value !== "classified").map((s) => ({ key: s.value, label: s.label }));
  const filtersOn = !!(
    filters.source ||
    filters.received_from ||
    filters.batch ||
    filters.age ||
    filters.kind ||
    filters.q ||
    filters.checks.length
  );

  useEffect(() => {
    if (open) tableRef.current?.querySelector(`[data-row-key="${open.id}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  function onTableKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if ((e.target as HTMLElement).closest("input, textarea, .ant-select, .ant-pagination")) return;
    e.preventDefault();
    if (!rows.length) return;
    const i = rows.findIndex((r) => r.id === open?.id);
    const next = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i < 0 ? 0 : i - 1);
    setOpenId(rows[next].id);
  }

  function chooseQueue(q: Queue) {
    setQueue(q);
    setChecked([]);
    if (tab !== "inbox") setParams({}, { replace: true });
  }

  const left = (
    <>
      <PanelSection title="Queues">
        {QUEUES.map((q) => (
          <ListRow
            key={q.value}
            selected={tab === "inbox" && queue === q.value}
            title={q.label}
            trailing={<span className="num muted">{queueCount(q.value) ?? ""}</span>}
            onClick={() => chooseQueue(q.value)}
          />
        ))}
      </PanelSection>
      <PanelSection title="Processing">
        <ListRow
          selected={tab === "processing"}
          title="Processing jobs"
          meta="text and OCR"
          onClick={() => setParams({ tab: "processing" }, { replace: true })}
        />
      </PanelSection>
      {tab === "inbox" && (
        <PanelSection
          title="Filters"
          extra={
            filtersOn ? (
              <Button
                type="link"
                size="small"
                style={{ padding: 0, height: 20 }}
                onClick={() => setFilters({ received_from: "", q: "", checks: [] })}
              >
                Clear
              </Button>
            ) : undefined
          }
        >
          <div className="filter-stack">
            <Input.Search
              size="small"
              aria-label="Search inbox"
              placeholder="Label, title, file name or source"
              allowClear
              onSearch={(v) => set({ q: v })}
            />
            <Select
              size="small"
              allowClear
              aria-label="How it was obtained"
              placeholder="How obtained"
              value={filters.source}
              onChange={(v) => set({ source: v })}
              options={METHODS}
            />
            <Input
              size="small"
              aria-label="Received from"
              placeholder="Received from"
              allowClear
              value={filters.received_from}
              onChange={(e) => set({ received_from: e.target.value })}
            />
            <Select
              size="small"
              allowClear
              aria-label="Import batch"
              placeholder="Import batch"
              value={filters.batch}
              onChange={(v) => set({ batch: v })}
              options={(data?.batches ?? []).map((b) => ({
                value: b.id,
                label: `${b.label} · ${formatDate(b.created_at)}`,
              }))}
            />
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <Select
                size="small"
                allowClear
                aria-label="Age"
                placeholder="Age"
                value={filters.age}
                onChange={(v) => set({ age: v })}
                options={AGES}
              />
              <Select
                size="small"
                allowClear
                aria-label="File type"
                placeholder="Type"
                value={filters.kind}
                onChange={(v) => set({ kind: v })}
                options={KINDS}
              />
            </div>
            <Checkbox.Group
              style={{ display: "grid", gap: 2 }}
              value={filters.checks}
              onChange={(v) => set({ checks: v as CheckKey[] })}
              options={CHECKS.map((c) => ({ value: c.key, label: c.label }))}
            />
          </div>
        </PanelSection>
      )}
      <p className="note" style={{ padding: "0 12px" }}>
        Private to you. Nothing here is visible in a proceeding until you assign it.
      </p>
    </>
  );

  const right = bulk ? (
    <>
      <div className="item-head">
        <div className="item-head__title">
          <span className="num">{checked.length}</span>
          <span>items selected</span>
        </div>
        <div className="note" style={{ margin: 0 }}>
          {rows
            .filter((r) => checked.includes(r.id))
            .map((r) => r.label)
            .join(", ")}
        </div>
      </div>
      <PanelSection title="Review status">
        <Select
          size="small"
          aria-label="Set review status for the selected items"
          placeholder="Set review status…"
          style={{ width: "100%" }}
          value={null}
          onChange={(v: IntakeStatus) => setStatus.mutate({ ids: checked, status: v })}
          options={statusMenu.map((s) => ({ value: s.key, label: s.label }))}
        />
      </PanelSection>
      <PanelSection title="Assign to proceeding">
        <AssignForm ids={checked} onDone={() => setChecked([])} />
      </PanelSection>
    </>
  ) : open ? (
    <TriagePanel
      row={open}
      statusPending={
        setStatus.isPending && setStatus.variables?.ids.includes(open.id) ? setStatus.variables.status : undefined
      }
      onStatus={(status) => setStatus.mutate({ ids: [open.id], status })}
    />
  ) : (
    <div className="empty-line">Select an item to triage it, or tick several to assign them together.</div>
  );

  return (
    <Workspace
      id="inbox"
      reveal={{ right: open?.id ?? (bulk ? checked.length : undefined) }}
      left={{ label: "Inbox queues and filters", title: "Evidence inbox", content: left }}
      right={
        tab === "inbox"
          ? {
              label: "Triage",
              title: bulk ? "Triage · selection" : open ? `Triage · ${open.label}` : "Triage",
              content: right,
            }
          : undefined
      }
    >
      {tab === "processing" ? (
        <ProcessingTable />
      ) : (
        <>
          <Toolbar>
            <span style={{ fontWeight: 600 }}>{QUEUES.find((q) => q.value === queue)?.label}</span>
            <span className="muted num" style={{ fontSize: 12 }}>
              {data ? `${data.total} item(s)` : ""}
            </span>
            {checked.length > 0 && (
              <>
                <span className="num" style={{ fontSize: 12, fontWeight: 600 }}>
                  {checked.length} selected
                </span>
                <Dropdown
                  menu={{
                    items: statusMenu,
                    onClick: ({ key }) => setStatus.mutate({ ids: checked, status: key as IntakeStatus }),
                  }}
                >
                  <Button size="small">Set review status</Button>
                </Dropdown>
                <Button size="small" type="text" onClick={() => setChecked([])}>
                  Clear selection
                </Button>
              </>
            )}
          </Toolbar>
          <div
            ref={tableRef}
            className="dense-table"
            tabIndex={0}
            role="region"
            aria-label="Inbox items. Use the up and down arrow keys to move between items."
            onKeyDown={onTableKey}
          >
            <Table<InboxRow>
              rowKey="id"
              size="small"
              loading={inbox.isPending}
              dataSource={rows}
              pagination={{ pageSize: 100, hideOnSinglePage: true, size: "small" }}
              tableLayout="fixed"
              sticky
              scroll={{ x: 700 }}
              rowClassName={(r) => (r.id === open?.id ? "is-selected" : "")}
              rowSelection={{
                columnWidth: 32,
                selectedRowKeys: checked,
                onChange: (keys) => setChecked(keys as number[]),
              }}
              onRow={(r) => ({
                ...rowMenu.rowProps(r),
                onClick: () => setOpenId(r.id),
                "aria-selected": r.id === open?.id,
              })}
              locale={{
                emptyText: (
                  <Empty image={<InboxOutlined style={{ fontSize: 32, color: "var(--c-text-3)" }} />} description="Nothing matches" />
                ),
              }}
              columns={[
                {
                  title: "Label",
                  dataIndex: "label",
                  width: 84,
                  render: (v: string) => <span className="mono">{v}</span>,
                },
                {
                  title: "Item",
                  render: (_, r) => (
                    <span className="cell-ellipsis" title={`${r.title}\n${r.original_filename} · ${bytes(r.size)}`}>
                      {r.title}
                      {r.is_synthetic && <span className="muted"> · synthetic</span>}
                    </span>
                  ),
                },
                { title: "Kind", dataIndex: "kind", width: 72, render: (v: string | null) => kindLabel(v) },
                {
                  // Review state, with processing only when it needs attention (most rows have succeeded):
                  // the table then fits the centre without scrolling sideways.
                  title: "Status",
                  dataIndex: "status",
                  width: 148,
                  render: (v: IntakeStatus, r) => (
                    <>
                      <ReviewStatus s={v} />
                      {r.processing && r.processing.status !== "succeeded" && (
                        <div style={{ fontSize: 12 }}>
                          <JobState row={r} />
                        </div>
                      )}
                    </>
                  ),
                },
                {
                  title: "Proceedings",
                  width: 88,
                  render: (_, r) =>
                    approvedCodes(r).length ? (
                      <span className="mono" title={approvedCodes(r).map((g) => `${g.code}: ${g.purpose} · ${g.audience}`).join("\n")}>
                        {[...new Set(approvedCodes(r).map((g) => g.code))].map((c, i) => (
                          <Fragment key={c}>
                            {i > 0 && ", "}
                            <RefLink to={inProceeding(c, r.label)}>{c}</RefLink>
                          </Fragment>
                        ))}
                      </span>
                    ) : (
                      <span className="muted">None yet</span>
                    ),
                },
                { title: "Flags", width: 48, render: (_, r) => <FlagBadges flags={r.flags} dots /> },
                {
                  title: "Added",
                  dataIndex: "created_at",
                  width: 108,
                  render: (v: string) => <span className="num">{shortDate(v)}</span>,
                },
              ]}
            />
            {rowMenu.nodes}
          </div>
        </>
      )}
    </Workspace>
  );
}

/** Right panel for one inbox item: triage facts, assignment, then the private review. */
function TriagePanel({
  row,
  statusPending,
  onStatus,
}: {
  row: InboxRow;
  statusPending?: IntakeStatus;
  onStatus: (s: IntakeStatus) => void;
}) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const retry = useMutation({
    mutationFn: (id: number) => api(`processing-jobs/${id}/retry`, { method: "POST" }),
    onSuccess: () => {
      message.success("Queued again");
      queryClient.invalidateQueries({ queryKey: ["processing-jobs"] });
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });
  const codes = approvedCodes(row);
  return (
    <>
      <div className="item-head">
        <div className="item-head__title">
          <span className="mono">{row.label}</span>
          <span>{row.title}</span>
        </div>
        <div className="note" style={{ margin: 0 }}>
          {row.original_filename} · {bytes(row.size)} · {kindLabel(row.kind)}
          {row.version ? ` · v${row.version}` : ""}
          {row.is_synthetic ? " · synthetic" : ""}
        </div>
      </div>

      <PanelSection title="Triage">
        <PropertyList>
          <Prop label="Review status">
            <Select
              size="small"
              aria-label="Change review status"
              value={statusPending ?? row.status}
              style={{ width: "100%" }}
              onChange={onStatus}
              options={INTAKE_STATUS.map((s) => ({ value: s.value, label: s.label }))}
            />
          </Prop>
          <Prop label="Proceedings">
            {codes.length ? (
              codes.map((g) => (
                <div key={`${g.code}-${g.purpose}-${g.audience}`}>
                  <RefLink to={inProceeding(g.code, row.label)} title={`Open this item in ${g.code}`}>
                    <span className="mono">{g.code}</span>
                  </RefLink>{" "}
                  <span className="muted">· {g.purpose} · {g.audience}</span>
                </div>
              ))
            ) : (
              <span className="muted">None yet</span>
            )}
          </Prop>
          <Prop label="Processing">
            <span style={{ display: "inline-flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
              <JobState row={row} />
              {row.processing?.can_retry && (
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0, height: 20 }}
                  loading={retry.isPending}
                  onClick={() => retry.mutate(row.processing!.id)}
                >
                  Retry
                </Button>
              )}
            </span>
            {row.processing?.error && (
              <div className="note" style={{ margin: 0, color: "#8a5a00" }}>
                {row.processing.failed_step ? `${row.processing.failed_step}: ` : ""}
                {row.processing.error}
              </div>
            )}
          </Prop>
          <Prop label="Obtained">{row.method_label}</Prop>
          <Prop label="From">{row.received_from || null}</Prop>
          <Prop label="Received">{row.received_on ? <span className="num">{row.received_on}</span> : null}</Prop>
          <Prop label="Added">
            <span className="num">{shortDate(row.created_at)}</span>
            {row.batch && <span className="muted"> · {row.batch.label}</span>}
          </Prop>
          {row.duplicates.length > 0 && (
            <Prop label="Duplicates">
              Identical bytes also held as <span className="mono">{row.duplicates.map((d) => d.label).join(", ")}</span>
            </Prop>
          )}
          {row.origin_proceeding && (
            <Prop label="Produced in">
              <RefLink to={`/c/${row.origin_proceeding}`} title="Open this proceeding">
                <span className="mono">{row.origin_proceeding}</span>
              </RefLink>
            </Prop>
          )}
          {row.conditions && (
            <Prop label="Conditions">
              <span style={{ color: "#8a5a00" }}>{row.conditions}</span>
            </Prop>
          )}
        </PropertyList>
      </PanelSection>

      <PanelSection title="Assign to proceeding">
        <AssignForm ids={[row.id]} />
      </PanelSection>

      <ReviewPanel key={row.label} label={row.label} />
    </>
  );
}
