import { BarsOutlined, InboxOutlined, PaperClipOutlined, SearchOutlined, SendOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Checkbox, Dropdown, Empty, Input, Segmented, Select, Table, Tooltip, type TableColumnType, type TableProps } from "antd";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { ListRow, PanelSection, Prop, PropertyList, Toolbar } from "@caseorg/ui/shell/parts";
import { MailAccountsModal } from "../correspondence/MailAccountsModal";
import { useMailSyncRuns } from "../correspondence/mailSyncRuns";
import { CaseSuggestions } from "../chats/inbox/CaseSuggestions";
import { FlagBadges } from "../evidence/FlagBadges";
import { bytes, kindLabel, shortDate } from "../evidence/kinds";
import { StatusDot } from "../evidence/StatusDot";
import "../evidence/dense.css";
import { AssignForm } from "./AssignForm";
import { InboxColumnHeader, INBOX_SELECTION_WIDTH, useInboxColumns } from "./InboxColumnLayout";
import { InboxMailRow, InboxMailWorkspace, inboxMailSidebar } from "./InboxMailWorkspace";
import { OutlookInboxFolders, type OutlookFolderAccount } from "./OutlookInboxFolders";
import { inboxFolderFromParams, inboxFolderParams, rememberedInboxFolder, rememberInboxFolder, type OutlookFolderSelection } from "./inboxFolderPreference";
import { useInboxRowMenu } from "./inboxMenus";
import { readInboxReaderLayout, saveInboxReaderLayout, type InboxReaderLayout } from "./inboxReaderLayout";
import { inboxSort, inboxSortLabels, searchInboxRows, sortInboxRows } from "./inboxTable";
import { ProcessingTable } from "./ProcessingTable";
import { ReviewPanel } from "./ReviewPanel";
import { INTAKE_STATUS, JOB_STATUS, METHODS, type InboxResponse, type InboxRow, type IntakeStatus } from "./types";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";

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

/** Correspondence inbox queues: in no case yet, in a case, or everything. */
type SortQueue = "unsorted" | "sorted" | "all";

/** Mail you sent (from a folder marked as sent mail) or everything else. */
type MailDirection = "all" | "received" | "sent";

const SORT_QUEUES: { value: SortQueue; label: string }[] = [
  { value: "unsorted", label: "Unsorted" },
  { value: "sorted", label: "Sorted" },
  { value: "all", label: "All" },
];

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
  proceeding?: string;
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
const inProceeding = (code: string, row: InboxRow) =>
  row.area === "correspondence"
    ? correspondenceUrl(code, row.label)
    : evidenceUrl(code, row.label);

/** Shared inbox for evidence triage and correspondence. */
export function InboxPage({ correspondence = false, username }: { correspondence?: boolean; username?: string }) {
  const { code: routeCode } = useParams<{ code?: string }>();
  const [params, setParams] = useSearchParams();
  const restoreFolder = correspondence && params.size === 0;
  const selectedFolder = useMemo(() => {
    if (!correspondence) return undefined;
    return restoreFolder && username ? rememberedInboxFolder(username) : inboxFolderFromParams(params);
  }, [correspondence, params, restoreFolder, username]);
  const mailAccount = selectedFolder?.account;
  const mailFolder = selectedFolder?.key;
  const messageId = correspondence ? Number(params.get("message")) || null : null;
  const sort = inboxSort(params.get("sort"));
  const tableSearch = correspondence ? (params.get("table_search") ?? "") : "";
  const tab = !correspondence && params.get("tab") === "processing" ? "processing" : "inbox";
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const defaultScope = correspondence ? "all" : routeCode ? "case" : "unassigned";
  const [scope, setScope] = useState<"case" | "unassigned" | "all">(defaultScope);
  const [accountsOpen, setAccountsOpen] = useState(false);
  const [readerLayout, setReaderLayout] = useState<InboxReaderLayout>(() => correspondence ? readInboxReaderLayout(username ?? "") : "right");
  const compactMail = correspondence && readerLayout === "right";
  const [queue, setQueue] = useState<Queue>("all");
  const [sortQueue, setSortQueue] = useState<SortQueue>("unsorted");
  const [mailDirection, setMailDirection] = useState<MailDirection>("all");
  const [filters, setFilters] = useState<Filters>({ received_from: "", q: "", checks: [] });
  const [checked, setChecked] = useState<number[]>([]);
  const [openId, setOpenId] = useState<number | null>(null);
  const tableRef = useRef<HTMLDivElement>(null);
  const mailSyncRuns = useMailSyncRuns(correspondence);
  const previousSyncRuns = useRef(mailSyncRuns.data);
  const columnLayout = useInboxColumns(correspondence);

  useEffect(() => {
    if (correspondence && previousSyncRuns.current && mailSyncRuns.data !== previousSyncRuns.current) {
      void queryClient.invalidateQueries({ queryKey: ["inbox"] });
    }
    previousSyncRuns.current = mailSyncRuns.data;
  }, [correspondence, mailSyncRuns.data, queryClient]);

  useEffect(() => {
    setScope(defaultScope);
    setFilters((f) => ({ ...f, proceeding: undefined, batch: undefined }));
    setChecked([]);
    setOpenId(null);
  }, [routeCode, defaultScope]);

  useEffect(() => {
    setChecked([]);
    setOpenId(null);
  }, [mailAccount, mailFolder, tableSearch]);

  function selectFolder(folder?: OutlookFolderSelection) {
    setChecked([]);
    setOpenId(null);
    setParams(inboxFolderParams(params, folder));
  }

  function showRow(id: number, replace = false) {
    if (!correspondence) {
      setOpenId(id);
      return;
    }
    const next = new URLSearchParams(params);
    next.set("message", String(id));
    next.set("pane", "message");
    setParams(next, { replace });
  }

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });

  const scopeParams = useMemo(() => {
    const p = new URLSearchParams();
    if (correspondence) {
      p.set("correspondence", "1");
      if (sortQueue === "unsorted") p.set("no_case", "1");
      else if (sortQueue === "sorted") p.set("sorted", "1");
      if (mailDirection !== "all") p.set("direction", mailDirection);
      return p;
    }
    if (scope === "case" && routeCode) p.set("proceeding", routeCode);
    else if (scope === "unassigned") p.set("no_case", "1");
    else if (filters.proceeding) p.set("proceeding", filters.proceeding);
    return p;
  }, [scope, routeCode, filters.proceeding, correspondence, sortQueue, mailDirection]);

  // Folders list every correspondence message, whichever queue is open, so a folder never disappears.
  const folderParams = correspondence ? "correspondence=1" : scopeParams.toString();
  const outlookFolders = useQuery({
    queryKey: ["inbox", "outlook-folders", folderParams],
    queryFn: ({ signal }) => api<{ results: OutlookFolderAccount[] }>(`correspondence/inbox-folders?${folderParams}`, { signal }),
    enabled: correspondence,
    staleTime: 30_000,
  });
  const folderAccounts = outlookFolders.data?.results ?? [];
  const folderPath = folderAccounts.find((a) => String(a.account_id) === mailAccount)?.folders.find((f) => f.key === mailFolder)?.path;
  const folderUnavailable = !!selectedFolder && !folderPath && (correspondence ? sortQueue === "all" : scope === "all") && !filters.proceeding &&
    outlookFolders.isSuccess && !outlookFolders.isFetching;

  useEffect(() => {
    if (!correspondence) return;
    if (folderUnavailable || restoreFolder) {
      setParams(inboxFolderParams(params, folderUnavailable ? undefined : selectedFolder), { replace: true });
    } else if (username && params.has("mail_folder")) {
      rememberInboxFolder(username, selectedFolder);
    }
  }, [correspondence, folderUnavailable, params, restoreFolder, selectedFolder, setParams, username]);

  const query = useMemo(() => {
    const p = new URLSearchParams(scopeParams);
    if (correspondence) p.set("sort", sort.server);
    if (mailAccount && mailFolder) {
      p.set("mail_account", mailAccount);
      p.set("mail_folder", mailFolder);
    }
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
  }, [scopeParams, queue, filters, mailAccount, mailFolder, correspondence, sort.server]);

  const inbox = useQuery({
    queryKey: ["inbox", query],
    queryFn: ({ signal }) => api<InboxResponse>(`inbox?${query}`, { signal }),
    refetchInterval: (q) =>
      q.state.data?.results.some((r) => ["queued", "running"].includes(r.processing?.status ?? "")) ? 3000 : false,
  });
  // Count for the "Failed processing" queue (scoped to the active case / view).
  const failedQuery = useMemo(() => {
    const p = new URLSearchParams(scopeParams);
    if (mailAccount && mailFolder) {
      p.set("mail_account", mailAccount);
      p.set("mail_folder", mailFolder);
    }
    p.set("has_failed_jobs", "1");
    p.set("count_only", "1");
    return p.toString();
  }, [scopeParams, mailAccount, mailFolder]);
  const failed = useQuery({
    queryKey: ["inbox", failedQuery],
    queryFn: ({ signal }) => api<{ total: number }>(`inbox?${failedQuery}`, { signal }),
    enabled: tab === "inbox",
    staleTime: 30_000,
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
    multipleCases: correspondence,
    rows: inbox.data?.results,
    checked,
    setChecked,
    openRow: showRow,
    setStatus: (ids, status) => setStatus.mutate({ ids, status }),
    inProceeding,
  });

  const data = inbox.data;
  const rows = useMemo(() => sortInboxRows(
    searchInboxRows(data?.results ?? [], tableSearch), sort.column, sort.descending,
  ), [data, tableSearch, sort.column, sort.descending]);
  const hasSearch = Boolean(tableSearch.trim());
  function changeSort(value?: string) {
    const next = new URLSearchParams(params);
    if (value) next.set("sort", value);
    else next.delete("sort");
    setParams(next);
  }

  const onTableChange: TableProps<InboxRow>["onChange"] = (_, __, changed, extra) => {
    if (!correspondence || extra.action !== "sort") return;
    const column = Array.isArray(changed) ? changed[0] : changed;
    changeSort(column?.order && column.columnKey ? `${column.order === "descend" ? "-" : ""}${column.columnKey}` : undefined);
  };
  const sortOrder = (column: string) =>
    correspondence && sort.column === column ? (sort.descending ? "descend" as const : "ascend" as const) : null;
  const labelColumn: TableColumnType<InboxRow> = {
    title: "Label", key: "label", dataIndex: "label", width: 132,
    sorter: correspondence, sortOrder: sortOrder("label"),
    render: (value: string) => <span className="mono">{value}</span>,
    ...columnLayout.column("label", "Label"),
  };
  const set = (patch: Partial<Filters>) => setFilters((f) => ({ ...f, ...patch }));
  const counts = data?.status_counts;
  const queueCount = (q: Queue): number | undefined => {
    if (q === "failed") return failed.data?.total;
    if (!counts) return undefined;
    if (q === "all") return Object.values(counts).reduce((a, b) => a + b, 0);
    return counts[q] ?? 0;
  };

  const open = rows.find((r) => r.id === (messageId ?? openId)) ?? (checked.length === 1 ? rows.find((r) => r.id === checked[0]) : undefined);
  const bulk = checked.length > 1;
  const statusMenu = INTAKE_STATUS.filter((s) => s.value !== "classified").map((s) => ({ key: s.value, label: s.label }));
  const filtersOn = !!(
    filters.proceeding ||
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
    const nextId = rows[next].id;
    showRow(nextId, true);
    if ((e.target as HTMLElement).closest(".inbox-mail-row")) {
      tableRef.current?.querySelector<HTMLButtonElement>(`[data-row-key="${nextId}"] .inbox-mail-row`)?.focus();
    }
  }

  function chooseQueue(q: Queue) {
    setQueue(q);
    setChecked([]);
    if (tab !== "inbox") setParams({}, { replace: true });
  }

  const chooseSortQueue = (q: SortQueue) => {
    setSortQueue(q);
    setChecked([]);
    if (params.has("message") || params.has("pane")) {
      const next = new URLSearchParams(params);
      next.delete("message");
      next.delete("pane");
      setParams(next, { replace: true });
    }
  };
  const left = correspondence ? (
    <>
      <PanelSection title="Correspondence">
        {SORT_QUEUES.map((q) => (
          <ListRow
            key={q.value}
            selected={sortQueue === q.value}
            title={q.label}
            meta={q.value === "unsorted" ? "in no case yet" : q.value === "sorted" ? "in a case" : undefined}
            trailing={<span className="num muted">{data?.sort_counts?.[q.value] ?? ""}</span>}
            onClick={() => chooseSortQueue(q.value)}
          />
        ))}
        <div style={{ padding: "6px 12px 4px" }}>
          <Segmented
            size="small"
            block
            aria-label="Show received or sent mail"
            value={mailDirection}
            onChange={(v) => {
              setMailDirection(v as MailDirection);
              setChecked([]);
            }}
            options={[
              { value: "all", label: "All" },
              { value: "received", label: "Received" },
              { value: "sent", label: "Sent" },
            ]}
          />
        </div>
      </PanelSection>
      {(folderAccounts.length > 0 || selectedFolder) && (
        <OutlookInboxFolders accounts={folderAccounts} selected={selectedFolder} onSelect={selectFolder} />
      )}
      <p className="note" style={{ padding: "0 12px" }}>
        Emails and letters that are in no case yet wait under Unsorted. Select one or several and use Move to case:
        attachments go with their email.
      </p>
    </>
  ) : (
    <>
      <PanelSection title="Scope">
        <div style={{ padding: "0 12px 4px" }}>
          <Segmented
            size="small"
            block
            value={scope}
            onChange={(v) => {
              setScope(v as "case" | "unassigned" | "all");
              setFilters((f) => ({ ...f, proceeding: undefined, batch: undefined }));
              setChecked([]);
              setOpenId(null);
              if (correspondence && (params.has("message") || params.has("pane"))) {
                const next = new URLSearchParams(params);
                next.delete("message");
                next.delete("pane");
                setParams(next, { replace: true });
              }
            }}
            options={correspondence ? [
              { value: "all", label: "All mail" },
              { value: "unassigned", label: "Unassigned" },
            ] : [
              ...(routeCode ? [{ value: "case", label: "This case" }] : []),
              { value: "unassigned", label: "Unassigned" },
              { value: "all", label: "All cases" },
            ]}
          />
        </div>
      </PanelSection>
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
      {!correspondence && <PanelSection title="Processing">
        <ListRow
          selected={tab === "processing"}
          title="Processing jobs"
          meta="text and OCR"
          onClick={() => setParams({ tab: "processing" }, { replace: true })}
        />
      </PanelSection>}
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
            {scope === "all" && (
              <Select
                size="small"
                allowClear
                aria-label="Proceeding"
                placeholder="Proceeding (all cases)"
                value={filters.proceeding}
                onChange={(v) => set({ proceeding: v })}
                options={(proceedings.data ?? []).map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` }))}
              />
            )}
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
        {scope === "case"
          ? "Showing items assigned to this case. Switch to Unassigned for new imports not yet assigned to a case."
          : scope === "unassigned"
            ? "Showing items not yet assigned to any case. Unassigned items stay private until you assign them."
            : "Showing items across all cases. Documents stay only in the case they were added to unless you link them."}
      </p>
    </>
  );

  const pane = params.get("pane");
  const movingMessage = pane === "sort" || pane === "review";
  const corrRight = correspondence ? inboxMailSidebar({
    open, bulk, outlookFolder: folderPath,
    selectedRows: bulk ? rows.filter((r) => checked.includes(r.id)) : [],
    onDone: () => setChecked([]),
  }) : undefined;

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
      <PanelSection title={correspondence ? "Assign to cases" : "Assign to proceeding"}>
        <AssignForm ids={checked} multiple={correspondence} onDone={() => setChecked([])} />
      </PanelSection>
    </>
  ) : open ? (
    <TriagePanel
      row={open}
      correspondence={correspondence}
      outlookFolder={folderPath}
      statusPending={
        setStatus.isPending && setStatus.variables?.ids.includes(open.id) ? setStatus.variables.status : undefined
      }
      onStatus={(status) => setStatus.mutate({ ids: [open.id], status })}
    />
  ) : (
    <div className="empty-line">
      {correspondence ? "Select an email to read it, or tick several to assign them together." : "Select an item to triage it, or tick several to assign them together."}
    </div>
  );

  const table = (
    <div
      ref={tableRef}
      className={`dense-table${compactMail ? " inbox-mail-compact" : ""}`}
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
        scroll={compactMail ? undefined : { x: columnLayout.scrollWidth }}
        components={correspondence && !compactMail ? { header: { cell: InboxColumnHeader } } : undefined}
        onChange={onTableChange}
        rowClassName={(r) => (r.id === open?.id ? "is-selected" : "")}
        rowSelection={{
          columnWidth: INBOX_SELECTION_WIDTH,
          selectedRowKeys: checked,
          onChange: (keys) => setChecked(keys as number[]),
          getCheckboxProps: correspondence ? (r) => ({ "aria-label": `Select ${r.label}` }) : undefined,
        }}
        onRow={(r) => ({
          ...rowMenu.rowProps(r),
          onClick: () => showRow(r.id),
          "aria-selected": r.id === open?.id,
        })}
        locale={{
          emptyText: (
            <Empty image={<InboxOutlined style={{ fontSize: 32, color: "var(--c-text-3)" }} />}
              description={hasSearch ? "No items match your search" : "Nothing matches"} />
          ),
        }}
        columns={compactMail ? [{
          title: "Sender and subject",
          key: "message",
          render: (_, row) => <InboxMailRow row={row} selected={row.id === open?.id} />,
        }] : [
          ...(correspondence ? [{
            title: "From",
            key: "from",
            sorter: true,
            sortOrder: sortOrder("from"),
            render: (_: unknown, r: InboxRow) => (
              <span className="cell-ellipsis" title={[r.direction === "outgoing" ? "Sent by you" : "", r.sender_name, r.sender_address].filter(Boolean).join(" · ")}>
                {r.direction === "outgoing" && <><SendOutlined aria-hidden style={{ marginInlineEnd: 4 }} /><span className="muted">Sent · </span></>}
                {r.sender_name || r.sender_address || "—"}
              </span>
            ),
            ...columnLayout.column("from", "From"),
          }] : [labelColumn]),
          {
            title: correspondence ? "Subject" : "Item",
            key: "subject",
            sorter: correspondence,
            sortOrder: sortOrder("subject"),
            render: (_, r) => (
              <span className="cell-ellipsis" title={`${r.title}\n${r.original_filename} · ${bytes(r.size)}`}>
                {correspondence && r.has_attachments && <PaperClipOutlined aria-label="Has attachments" style={{ marginInlineEnd: 5 }} />}
                {r.title}
                {r.is_synthetic && <span className="muted"> · synthetic</span>}
              </span>
            ),
            ...columnLayout.column("subject", "Subject"),
          },
          ...(correspondence ? [{
            title: "Sent",
            key: "sent",
            dataIndex: "sent_at",
            sorter: true,
            sortDirections: ["descend" as const, "ascend" as const, "descend" as const],
            sortOrder: sortOrder("sent"),
            render: (value: string | null | undefined) => (
              <span className="num inbox-mail-date" title={formatDateTime(value, { seconds: true })}>{shortDate(value) || "—"}</span>
            ),
            ...columnLayout.column("sent", "Sent"),
          }, labelColumn] : []),
          { title: "Kind", key: "kind", dataIndex: "kind", width: 72, sorter: correspondence,
            sortOrder: sortOrder("kind"), render: (v: string | null) => kindLabel(v),
            ...columnLayout.column("kind", "Kind") },
          ...(correspondence ? [] : [{
            // Review state, with processing only when it needs attention (most rows have succeeded):
            // the table then fits the centre without scrolling sideways.
            title: "Status",
            key: "status",
            dataIndex: "status",
            width: 148,
            sorter: correspondence,
            sortOrder: sortOrder("status"),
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
            ...columnLayout.column("status", "Status"),
          } as TableColumnType<InboxRow>]),
          {
            title: correspondence ? "Cases" : "Proceedings",
            key: "proceedings",
            width: correspondence ? 114 : 88,
            sorter: correspondence,
            sortOrder: sortOrder("proceedings"),
            render: (_, r) =>
              approvedCodes(r).length ? (
                <span className="mono" title={approvedCodes(r).map((g) => `${g.code}: ${g.purpose} · ${g.audience}`).join("\n")}>
                  {[...new Set(approvedCodes(r).map((g) => g.code))].map((c, i) => (
                    <Fragment key={c}>
                      {i > 0 && ", "}
                      <RefLink to={inProceeding(c, r)}>{c}</RefLink>
                    </Fragment>
                  ))}
                </span>
              ) : (
                <span className="muted">{correspondence ? "Unsorted" : "None yet"}</span>
              ),
            ...columnLayout.column("proceedings", correspondence ? "Cases" : "Proceedings"),
          },
          { title: "Flags", key: "flags", width: correspondence ? 64 : 48, sorter: correspondence,
            sortOrder: sortOrder("flags"), render: (_, r) => <FlagBadges flags={r.flags} dots />,
            ...columnLayout.column("flags", "Flags") },
          {
            title: "Added",
            key: "added",
            dataIndex: "created_at",
            width: correspondence ? 114 : 108,
            sorter: correspondence,
            sortOrder: sortOrder("added"),
            render: (v: string) => <span className="num" title={formatDateTime(v, { seconds: true })}>{shortDate(v)}</span>,
            ...columnLayout.column("added", "Added"),
          },
          ...(correspondence ? [{
            key: "spacer",
            onHeaderCell: () => ({ className: "inbox-column-spacer", "aria-hidden": true }),
            onCell: () => ({ className: "inbox-column-spacer", "aria-hidden": true }),
          }] : []),
        ]}
      />
      {rowMenu.nodes}
    </div>
  );

  return (
    <Workspace
      id={correspondence ? "correspondence-inbox" : "inbox"}
      limits={correspondence ? { right: { def: 256, min: 224, max: 336 } } : undefined}
      reveal={{ right: correspondence ? (bulk || (movingMessage && open?.id)) : open?.id ?? (bulk ? checked.length : undefined) }}
      left={{
        label: "Inbox queues and filters",
        title: correspondence ? "Correspondence inbox" : "Evidence inbox",
        content: left,
      }}
      right={tab !== "inbox" ? undefined : correspondence ? corrRight : {
        label: "Triage",
        title: bulk ? "Triage · selection" : open ? `Triage · ${open.label}` : "Triage",
        content: right,
      }}
    >
      {tab === "processing" ? (
        <ProcessingTable scope={scope} proceeding={routeCode} />
      ) : (
        <>
          <Toolbar>
            {correspondence ? (
              <Button size="small" onClick={() => setAccountsOpen(true)}>Mail accounts</Button>
            ) : (
              <RefLink to="/correspondence/inbox">Correspondence inbox</RefLink>
            )}
            <span style={{ fontWeight: 600 }}>
              {correspondence ? SORT_QUEUES.find((q) => q.value === sortQueue)?.label : QUEUES.find((q) => q.value === queue)?.label}
            </span>
            {selectedFolder && <span className="muted">{folderPath ?? "Outlook folder"}</span>}
            <span className="muted num" style={{ fontSize: 12 }}>
              {data ? (hasSearch ? `${rows.length} of ${data.total} items` : `${data.total} item(s)`) : ""}
            </span>
            {correspondence && (
              <Input
                size="small"
                allowClear
                aria-label="Search correspondence"
                placeholder="Search messages"
                prefix={<SearchOutlined />}
                value={tableSearch}
                style={{ width: "min(190px, 68%)" }}
                onChange={(event) => {
                  const next = new URLSearchParams(params);
                  next.delete("message");
                  next.delete("pane");
                  if (event.target.value) next.set("table_search", event.target.value);
                  else next.delete("table_search");
                  setParams(next, { replace: true });
                }}
              />
            )}
            {checked.length > 0 && (
              <>
                <span className="num" style={{ fontSize: 12, fontWeight: 600 }}>
                  {checked.length} selected
                </span>
                {!correspondence && <Dropdown
                  menu={{
                    items: statusMenu,
                    onClick: ({ key }) => setStatus.mutate({ ids: checked, status: key as IntakeStatus }),
                  }}
                >
                  <Button size="small">Set review status</Button>
                </Dropdown>}
                <Button size="small" type="text" onClick={() => setChecked([])}>
                  Clear selection
                </Button>
              </>
            )}
            {compactMail && (
              <Dropdown menu={{
                selectable: true,
                selectedKeys: [sort.column],
                items: Object.entries(inboxSortLabels).map(([key, label]) => ({
                  key,
                  label: key === sort.column ? `${label} ${sort.descending ? "↓" : "↑"}` : label,
                })),
                onClick: ({ key }) => {
                  const descending = key === sort.column ? !sort.descending : key === "sent" || key === "added";
                  changeSort(`${descending ? "-" : ""}${key}`);
                },
              }} trigger={["click"]}>
                <Button size="small" icon={<BarsOutlined />} aria-label="Sort messages">Sort</Button>
              </Dropdown>
            )}
            {correspondence && (
              <Segmented<InboxReaderLayout>
                size="small"
                className="inbox-mail-toolbar-end"
                aria-label="Reading layout"
                value={readerLayout}
                onChange={(layout) => {
                  setReaderLayout(layout);
                  saveInboxReaderLayout(username ?? "", layout);
                }}
                options={[
                  { value: "right", label: "Reader right" },
                  { value: "above", label: "Reader above" },
                ]}
              />
            )}
          </Toolbar>
          {correspondence && mailSyncRuns.data?.results.filter((run) => run.status !== "complete").map((run) => (
            <div key={run.id} role="status" className="muted" style={{ padding: "6px 12px", fontSize: 12 }}>
              {run.status === "running"
                ? `${run.account_name} is syncing · ${run.folders_done} of ${run.folder_count} folders finished · ${run.imported_count} messages imported`
                : `${run.account_name} sync needs attention. Open Mail accounts for details.`}
            </div>
          ))}
          {correspondence ? <InboxMailWorkspace layout={readerLayout} list={table} open={open} /> : table}
          {correspondence && <MailAccountsModal code="" open={accountsOpen} onClose={() => setAccountsOpen(false)} />}
        </>
      )}
    </Workspace>
  );
}

/** Right panel for one inbox item: triage facts, assignment, then the private review. */
function TriagePanel({
  row,
  correspondence,
  outlookFolder,
  statusPending,
  onStatus,
}: {
  row: InboxRow;
  correspondence: boolean;
  outlookFolder?: string;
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
                  <RefLink to={inProceeding(g.code, row)} title={`Open this item in ${g.code}`}>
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
          {outlookFolder ? <Prop label="Outlook folder">{outlookFolder}</Prop> : <Prop label="From">{row.received_from || null}</Prop>}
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

      {row.kind === "chat" && codes.length === 0 && (
        <PanelSection title="Suggested cases">
          <CaseSuggestions
            acquisitionId={row.id}
            pending={["queued", "running"].includes(row.processing?.status ?? "")}
          />
        </PanelSection>
      )}

      <PanelSection title={correspondence ? "Assign to cases" : codes.length ? "Also assign to another proceeding" : "Assign to proceeding"}>
        <AssignForm ids={[row.id]} multiple={correspondence} assignedCodes={[...new Set(codes.map((g) => g.code))]} />
      </PanelSection>

      <ReviewPanel key={row.label} label={row.label} />
    </>
  );
}
