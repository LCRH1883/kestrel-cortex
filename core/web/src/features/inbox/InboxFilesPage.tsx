import { InboxOutlined, WarningOutlined, ErrorIcon, ClockCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, type TableColumnType } from "antd";
import { Fragment, useEffect, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { ViewTabs, type ViewTab } from "@caseorg/ui/lists/ViewTabs";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { FlagBadges } from "../evidence/FlagBadges";
import { bytes, kindLabel, shortDate } from "../evidence/kinds";
import { keepOpenRow } from "../keepOpenRow";
import { fileFields, filterCount, filterValue, NO_FILTERS, withFacet, type Filters } from "./fileFilters";
import { filePanelTabs, SelectedFiles } from "./FilePanel";
import { FilterPopover } from "./FilterPopover";
import type { DataColumn } from "./inboxColumnWidths";
import { InboxDecisions, InboxKeys, useInboxKeys } from "./InboxDecisions";
import { useInboxRowMenu } from "./inboxMenus";
import { InboxTable } from "./InboxRows";
import { QUEUE_TABS, QUEUE_WORDS, queueCount, SCOPE_WORDS, STATUS_WORDS, stepIndex, visibleChecks, type Queue, type Scope } from "./inboxQueues";
import { ProcessingTable } from "./ProcessingTable";
import { approvedCodes, inProceeding } from "./rowLinks";
import { READING_WORDS, STATUS_CHIP, type InboxRow, type IntakeStatus } from "./types";
import { useInboxData } from "./useInboxData";
import { useRetryJob } from "./useRetryJob";
import { useSettled } from "./useSettled";

const SCOPE_NOTES: Record<Scope, string> = {
  case: "Files in this case. Choose “Show: Not in a case” for new files that are not filed in a case yet.",
  unassigned: "Files not filed in any case yet. They stay private until you file them in a case.",
  all: "Files in every case. A file stays only in the case it was filed in unless you link it.",
};

/** Inbox › Files: files waiting to be sorted, and what was decided about the others. */
export function InboxFilesPage() {
  const { code: routeCode } = useParams<{ code?: string }>();
  const [params, setParams] = useSearchParams();
  const processing = params.get("tab") === "processing";
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const defaultScope = routeCode ? "case" : "unassigned";
  const [scope, setScope] = useListSetting<Scope>("InboxPage:scope", defaultScope);
  const [queue, setQueue] = useListSetting<Queue>("InboxPage:queue", "all");
  const [filters, setFilters] = useListSetting<Filters>("InboxPage:filters", NO_FILTERS);
  const [marked, setChecked] = useState<number[]>([]);
  const [openId, setOpenId] = useState<number | null>(null);
  const [part, setPart] = useState("decide");
  const [naming, setNaming] = useState(false);
  const search = useSettled(filters.q.trim());
  const from = useSettled(filters.received_from.trim());
  const retry = useRetryJob();

  useEffect(() => {
    setChecked([]);
    setOpenId(null);
  }, [routeCode, defaultScope]);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const scopeParams = useMemo(() => {
    const p = new URLSearchParams({ files: "1" });
    if (scope === "case" && routeCode) p.set("proceeding", routeCode);
    else if (scope === "unassigned") p.set("no_case", "1");
    else if (filters.proceeding) p.set("proceeding", filters.proceeding);
    return p;
  }, [scope, routeCode, filters.proceeding]);
  const query = useMemo(() => {
    const p = new URLSearchParams(scopeParams);
    if (queue === "failed") p.set("has_failed_jobs", "1");
    else if (queue !== "all") p.set("status", queue);
    if (filters.source) p.set("source", filters.source);
    if (from) p.set("received_from", from);
    if (filters.batch) p.set("batch", String(filters.batch));
    if (filters.age) p.set("age", filters.age);
    if (filters.kind) p.set("kind", filters.kind);
    if (search) p.set("q", search);
    for (const c of filters.checks) p.set(c, "1");
    return p.toString();
  }, [scopeParams, queue, filters, from, search]);

  const selectedId = openId ?? (marked.length === 1 ? marked[0] : null);
  const { data, source, loading, looking, error, refetch } = useInboxData(query, selectedId, filters.checks);
  // Count for "Could not be read" (scoped to the active case / view).
  const failedQuery = `${scopeParams}&has_failed_jobs=1&count_only=1`;
  const failed = useQuery({
    queryKey: ["inbox", failedQuery],
    queryFn: ({ signal }) => api<{ total: number }>(`inbox?${failedQuery}`, { signal }),
    enabled: !processing,
    staleTime: 30_000,
  });
  const setStatus = useMutation({
    mutationFn: ({ ids, status }: { ids: number[]; status: IntakeStatus }) =>
      api("inbox/bulk", { method: "POST", body: JSON.stringify({ ids, action: "status", status }) }),
    onSuccess: (_, v) => {
      message.success(`${v.ids.length === 1 ? "1 item" : `${v.ids.length} items`} moved to ${STATUS_WORDS[v.status]}`);
      queryClient.invalidateQueries({ queryKey: ["inbox"] });
    },
    onError: (e: Error) => message.error(e.message),
  });

  const tools = useListTools(source, {
    Label: (r) => r.label, Item: (r) => r.title, Filename: (r) => r.original_filename,
    Kind: (r) => kindLabel(r.kind), Status: (r) => r.status_label, Added: (r) => r.created_at,
    Cases: (r) => approvedCodes(r).map((grant) => grant.code).join(", "),
    Flags: (r) => r.flags.map((flag) => flag.label).join(", "),
  }, "inbox items");
  const rows = keepOpenRow(source, tools.rows, (r) => r.id === selectedId);
  // Never include a hidden item in bulk actions after a filter or scope change.
  const checked = marked.length ? visibleChecks(marked, rows) : marked;
  useEffect(() => {
    if (data && !looking && marked.length !== checked.length) setChecked(checked);
  }, [data, looking, marked, checked]);
  const decide = (ids: number[], status: IntakeStatus) => setStatus.mutate({ ids, status });
  const rowMenu = useInboxRowMenu({ rows, checked, setChecked, openRow: setOpenId, setStatus: decide, inProceeding });

  const open = rows.find((r) => r.id === selectedId);
  const bulk = checked.length > 1;
  useInboxKeys(!processing, {
    move: (step) => {
      const i = stepIndex(rows.length, rows.findIndex((r) => r.id === open?.id), step);
      if (i >= 0) setOpenId(rows[i].id);
    },
    decide: (status) => {
      const ids = bulk ? checked : open ? [open.id] : [];
      if (ids.length) decide(ids, status);
    },
  });

  const filtered = queue !== "all" || filterCount(filters) > 0;
  function clearFilters() {
    setQueue("all");
    setFilters(NO_FILTERS);
    tools.clearFilters();
  }
  const counts = data?.status_counts;
  const tabs: ViewTab[] = [
    ...QUEUE_TABS.map((q) => ({ key: q as string, label: QUEUE_WORDS[q], count: queueCount(q, counts, failed.data?.total) })),
    { key: "processing", label: "Text reading jobs", count: null, title: "Every time the app read a file's text, or tried to" },
  ];
  function openTab(key: string) {
    if (key === "processing") return setParams({ tab: "processing" }, { replace: true });
    setQueue(key as Queue);
    setChecked([]);
    if (processing) setParams({}, { replace: true });
  }
  const waiting = counts ? counts.unreviewed + counts.in_review : 0;
  const scopes: Scope[] = routeCode ? ["case", "unassigned", "all"] : ["unassigned", "all"];
  const scopeMenu = (
    <PickMenu label="Show" value={scope} options={scopes.map((s) => ({ value: s, label: SCOPE_WORDS[s] }))}
      onChange={(v) => {
        setScope(v);
        setFilters((f) => ({ ...f, proceeding: undefined, batch: undefined }));
        setChecked([]);
        setOpenId(null);
      }} />
  );

  const columns = (shown: DataColumn[]): (TableColumnType<InboxRow> & { key: DataColumn; title: string })[] => [
    { title: "Label", key: "label", render: (_, r) => {
      const codes = approvedCodes(r).map((g) => g.code);
      const code = codes.find((c) => c === routeCode) ?? codes[0];
      return code ? <RefLink className="id" to={inProceeding(code, r)} title={`Open ${r.label} in ${code}`}>{r.label}</RefLink>
        : <span className="mono">{r.label}</span>;
    } },
    { title: "Item", key: "subject", render: (_, r) => {
      const more = [!approvedCodes(r).length && "Not in a case yet", r.is_synthetic && "synthetic",
        !shown.includes("kind") && kindLabel(r.kind)].filter(Boolean).join(" · ");
      return (
        <div className="inbox-cell" title={`${r.title}\n${r.original_filename} · ${bytes(r.size)}`}>
          <span className="inbox-cell-line"><span className="cell-ellipsis">{r.title}</span></span>
          <SecondLine row={r} more={more} retry={() => retry.mutate(r.processing!.id)} busy={retry.isPending && retry.variables === r.processing?.id} />
          {!shown.includes("flags") && <FlagBadges flags={r.flags} />}
        </div>
      );
    } },
    { title: "Kind", key: "kind", render: (_, r) => kindLabel(r.kind) },
    { title: "Status", key: "status", render: (_, r) => <StatusChip tone={STATUS_CHIP[r.status]}>{STATUS_WORDS[r.status]}</StatusChip> },
    { title: "Case", key: "proceedings", render: (_, r) => {
      const granted = approvedCodes(r);
      return granted.length ? (
        <span title={granted.map((g) => `${g.code}: ${g.purpose} · ${g.audience}`).join("\n")}>
          {[...new Set(granted.map((g) => g.code))].map((c, i) => (
            <Fragment key={c}>{i > 0 && ", "}<RefLink className="id" to={inProceeding(c, r)}>{c}</RefLink></Fragment>
          ))}
        </span>
      ) : <span className="muted"><span aria-hidden>—</span><span className="sr-only">Not in a case</span></span>;
    } },
    { title: "Flags", key: "flags", render: (_, r) => <FlagBadges flags={r.flags} dots /> },
    { title: "Added", key: "added", render: (_, r) => <span className="num" title={formatDateTime(r.created_at, { seconds: true })}>{shortDate(r.created_at)}</span> },
  ];

  const activeFilters = filtered || tools.active;
  return (
    <Workspace
      id="inbox"
      limits={{ right: { def: 348, min: 310 } }}
      reveal={{ right: open?.id ?? (bulk ? checked.length : undefined) }}
      right={processing ? undefined : bulk ? {
        label: "Decide", title: "Selected files",
        content: <SelectedFiles rows={rows.filter((r) => checked.includes(r.id))} onDone={() => setChecked([])} />,
      } : open ? {
        label: "Decide",
        activeTab: part,
        onTabChange: setPart,
        tabs: filePanelTabs({
          row: open, retry,
          pending: setStatus.isPending && setStatus.variables?.ids.includes(open.id) ? setStatus.variables.status : undefined,
          onStatus: (status) => decide([open.id], status),
        }),
        menu: rowMenu.itemsFor(open),
      } : undefined}
    >
      <PageHeader title="Files to sort" sub={counts && !processing ? (waiting ? `${waiting} waiting for you` : "Nothing waiting") : undefined} />
      <PageTabs>
        <ViewTabs label="Inbox files" tabs={tabs} active={processing ? "processing" : queue} controls="inbox-files" onSelect={openTab} />
      </PageTabs>
      {processing ? <ProcessingTable scope={scopeParams.has("proceeding") ? "case" : scope}
        proceeding={scopeParams.get("proceeding") ?? undefined} scopeMenu={scopeMenu} /> : <>
        <div className="inbox-bar">
          <FilterBar label="Inbox filters"
            search={{ value: filters.q, onChange: (q) => setFilters((f) => ({ ...f, q })), label: "Search the Inbox",
              placeholder: "Label, title, file name or source" }}
            fields={fileFields({ allCases: scope === "all", proceedings: proceedings.data ?? [], batches: data?.batches ?? [] })}
            value={filterValue(filters)}
            onChange={(next, key) => setFilters((f) => withFacet(f, next, key))}
            pills={filters.received_from ? [{ key: "received", text: `Received from: ${filters.received_from}`,
              onRemove: () => setFilters((f) => ({ ...f, received_from: "" })) }] : []}
            onClearAll={activeFilters ? clearFilters : undefined}
            trailing={<>
              <span className="inbox-bar-lead">
                <FilterPopover label="Received from" open={naming} onOpenChange={setNaming}>
                  <Input autoFocus allowClear aria-label="Received from" placeholder="A name or an organisation" value={filters.received_from}
                    onChange={(e) => setFilters((f) => ({ ...f, received_from: e.target.value }))} onPressEnter={() => setNaming(false)} />
                </FilterPopover>
                {scopeMenu}
              </span>
              <span className="muted num" role="status">{data ? tools.count(["file", "files"]) : ""}</span>
              {tools.controls}
            </>} />
        </div>
        {error && <Alert type="error" showIcon title={error.message} action={<Button size="small" onClick={() => refetch()}>Retry</Button>} />}
        {data && selectedId && !open && !bulk && !looking && (
          <div role="status" className="inbox-notice">
            Item {selectedId} is missing from {activeFilters ? "the filtered list" : "the loaded list"}.
            {activeFilters && <Button type="link" size="small" onClick={clearFilters}>Clear filters</Button>}
          </div>
        )}
        <div id="inbox-files" className="inbox-list">
          <InboxTable rows={rows} open={open} selectedId={selectedId} resetPage={query} onOpen={(id) => setOpenId(id)}
            checked={checked} setChecked={setChecked} rowMenu={rowMenu} columns={columns} loading={loading}
            label="Inbox items. Use the up and down arrow keys to move between items."
            empty={activeFilters
              ? <EmptyState title="No files match" actions={<Button onClick={clearFilters}>Show everything</Button>} />
              : <EmptyState icon={<InboxOutlined />} title="No files here yet">Files you add wait here until you file them in a case.</EmptyState>} />
          {bulk && (
            <div className="bulk-bar" role="group" aria-label="Selected files">
              <span className="num">{checked.length} selected</span>
              <InboxDecisions pending={setStatus.isPending ? setStatus.variables?.status : undefined} onDecide={(v) => decide(checked, v)} />
              <Button type="text" onClick={() => setChecked([])}>Clear selection</Button>
            </div>
          )}
        </div>
        {!open && !bulk && <><p className="inbox-foot">{SCOPE_NOTES[scope]}</p><InboxKeys /></>}
      </>}
    </Workspace>
  );
}

/** The line under a title: its quiet facts, and that its text was not (fully) read, with "Try again" where that can help. */
function SecondLine({ row, more, retry, busy }: { row: InboxRow; more: string; retry: () => void; busy: boolean }) {
  const job = row.processing;
  const words = job && READING_WORDS[job.status];
  if (!words) return more ? <span className="inbox-cell-line inbox-cell-more"><span className="cell-ellipsis">{more}</span></span> : null;
  return (
    <span className="inbox-cell-line inbox-cell-more" title={job!.error || undefined}>
      {job!.status === "failed" ? <ErrorIcon className="inbox-cell-err" aria-hidden />
        : job!.status === "partial" ? <WarningOutlined className="inbox-cell-warn" aria-hidden /> : <ClockCircleOutlined aria-hidden />}
      <span className="cell-ellipsis">{[words, more].filter(Boolean).join(" · ")}</span>
      {job!.can_retry && <Button type="link" size="small" loading={busy} aria-label={`Try reading ${row.label} again`}
        onClick={(e) => { e.stopPropagation(); retry(); }}>Try again</Button>}
    </span>
  );
}
