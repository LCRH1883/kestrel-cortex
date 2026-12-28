import { DisplayIcon, FolderOutlined, InboxOutlined, PaperClipOutlined, SendOutlined, SortAscendingOutlined, SortDescendingOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, type TableColumnType, type TableProps } from "antd";
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useMailSyncRuns } from "../correspondence/mailSyncRuns";
import { FlagBadges } from "../evidence/FlagBadges";
import { kindLabel, shortDate } from "../evidence/kinds";
import { keepOpenRow } from "../keepOpenRow";
import { FilterPopover } from "./FilterPopover";
import type { DataColumn } from "./inboxColumnWidths";
import { inboxFolderFromParams, inboxFolderParams, rememberedInboxFolder, rememberInboxFolder, type OutlookFolderSelection } from "./inboxFolderPreference";
import { InboxMailRow, inboxMailSidebar, MailReader } from "./InboxMailWorkspace";
import { useInboxRowMenu } from "./inboxMenus";
import { visibleChecks } from "./inboxQueues";
import { readInboxReaderLayout, saveInboxReaderLayout, type InboxReaderLayout } from "./inboxReaderLayout";
import { InboxTable } from "./InboxRows";
import { inboxSort, inboxSortLabels, searchInboxRows, sortInboxRows } from "./inboxTable";
import { OutlookInboxFolders, type OutlookFolderAccount } from "./OutlookInboxFolders";
import { approvedCodes, inProceeding, subjectOf } from "./rowLinks";
import type { InboxRow } from "./types";
import { SuggestedCase, useFileSuggested } from "./SuggestedCase";
import { useInboxData } from "./useInboxData";
import { usePageHints } from "./usePageHints";

/** To file (in no case yet), filed (in a case), or everything. */
type SortQueue = "unsorted" | "sorted" | "all";
/** Mail you sent (from a folder marked as sent mail) or everything else. */
type MailDirection = "all" | "received" | "sent";

const SORT_QUEUES: { key: SortQueue; label: string }[] = [
  { key: "unsorted", label: "To file" },
  { key: "sorted", label: "Filed" },
  { key: "all", label: "Everything" },
];
const DIRECTIONS: { value: MailDirection; label: string }[] = [
  { value: "all", label: "All" },
  { value: "received", label: "Received" },
  { value: "sent", label: "Sent" },
];

/** Inbox › Mail: emails and letters, read beside the list (or above it) and filed in a case. */
export function InboxMailPage({ username }: { username?: string }) {
  const [params, setParams] = useSearchParams();
  const restoreFolder = params.size === 0;
  const selectedFolder = useMemo(
    () => (restoreFolder && username ? rememberedInboxFolder(username) : inboxFolderFromParams(params)),
    [params, restoreFolder, username],
  );
  const mailAccount = selectedFolder?.account;
  const mailFolder = selectedFolder?.key;
  const messageId = Number(params.get("message")) || null;
  const sort = inboxSort(params.get("sort"));
  const search = params.get("table_search") ?? "";
  const pane = params.get("pane");
  const queryClient = useQueryClient();
  const [readerLayout, setReaderLayout] = useState<InboxReaderLayout>(() => readInboxReaderLayout(username ?? ""));
  const beside = readerLayout === "right";
  const [queue, setQueue] = useListSetting<SortQueue>("InboxPage:sortQueue", "unsorted");
  const [direction, setDirection] = useListSetting<MailDirection>("InboxPage:mailDirection", "all");
  const [marked, setChecked] = useState<number[]>([]);
  const [choosingFolder, setChoosingFolder] = useState(false);
  // `pane=sort` and `pane=review` open the panel at filing; it sits under the message, or first when the reader is above.
  const [part, setPart] = useState("message");
  const syncRuns = useMailSyncRuns(true);
  const previousRuns = useRef(syncRuns.data);

  useEffect(() => {
    if (previousRuns.current && syncRuns.data !== previousRuns.current) {
      void queryClient.invalidateQueries({ queryKey: ["inbox"] });
    }
    previousRuns.current = syncRuns.data;
  }, [syncRuns.data, queryClient]);
  useEffect(() => setChecked([]), [mailAccount, mailFolder, search]);

  function selectFolder(folder?: OutlookFolderSelection) {
    setChecked([]);
    setChoosingFolder(false);
    setParams(inboxFolderParams(params, folder));
  }
  function showRow(id: number, replace = false, at = "message") {
    const next = new URLSearchParams(params);
    next.set("message", String(id));
    next.set("pane", at);
    setParams(next, { replace });
  }
  /** Change the address and close the open message. */
  function change(patch: Record<string, string | undefined>, replace = true) {
    const next = new URLSearchParams(params);
    next.delete("message");
    next.delete("pane");
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace });
  }

  const outlookFolders = useQuery({
    // Folders list every correspondence message, whichever view is open, so a folder never disappears.
    queryKey: ["inbox", "outlook-folders", "correspondence=1"],
    queryFn: ({ signal }) => api<{ results: OutlookFolderAccount[] }>("correspondence/inbox-folders?correspondence=1", { signal }),
    staleTime: 30_000,
  });
  const folderAccounts = outlookFolders.data?.results ?? [];
  const folderPath = folderAccounts.find((a) => String(a.account_id) === mailAccount)?.folders.find((f) => f.key === mailFolder)?.path;
  const folderUnavailable = !!selectedFolder && !folderPath && queue === "all" && outlookFolders.isSuccess && !outlookFolders.isFetching;
  useEffect(() => {
    if (folderUnavailable || restoreFolder) {
      const next = new URLSearchParams(params);
      next.set("mail_folder", "all");
      next.delete("mail_account");
      setParams(folderUnavailable ? next : inboxFolderParams(params, selectedFolder), { replace: true });
    } else if (username && params.has("mail_folder")) {
      rememberInboxFolder(username, selectedFolder);
    }
  }, [folderUnavailable, params, restoreFolder, selectedFolder, setParams, username]);

  const query = useMemo(() => {
    const p = new URLSearchParams({ correspondence: "1" });
    if (queue === "unsorted") p.set("no_case", "1");
    else if (queue === "sorted") p.set("sorted", "1");
    if (direction !== "all") p.set("direction", direction);
    p.set("sort", sort.server);
    if (mailAccount && mailFolder) {
      p.set("mail_account", mailAccount);
      p.set("mail_folder", mailFolder);
    }
    return p.toString();
  }, [queue, direction, sort.server, mailAccount, mailFolder]);
  const selectedId = messageId ?? (marked.length === 1 ? marked[0] : null);
  const { data, source, loading, looking, error, refetch } = useInboxData(query, selectedId);
  const matching = useMemo(
    () => sortInboxRows(searchInboxRows(source, search), sort.column, sort.descending),
    [source, search, sort.column, sort.descending],
  );
  const rows = keepOpenRow(source, matching, (r) => r.id === selectedId);
  // Never include a hidden item in bulk actions after a filter or scope change.
  const checked = marked.length ? visibleChecks(marked, rows) : marked;
  useEffect(() => {
    if (data && !looking && marked.length !== checked.length) setChecked(checked);
  }, [data, looking, marked, checked]);
  const toFileView = queue === "unsorted";
  const hints = usePageHints(toFileView);
  const filing = useFileSuggested((id) => { if (id === messageId) change({}); });
  const rowMenu = useInboxRowMenu({
    multipleCases: true, rows, checked, setChecked, openRow: showRow, inProceeding,
    suggested: {
      code: (row) => { const found = hints.of(row.id); return found?.codes.length === 1 ? found.codes[0] : undefined; },
      file: filing.file,
    },
    setStatus: () => {}, // mail has no review status: its menu offers none
  });
  const open = rows.find((r) => r.id === selectedId);
  const bulk = checked.length > 1;

  const filtered = !!selectedFolder || queue !== "all" || direction !== "all" || !!search;
  function clearFilters(openQueue: SortQueue = "all") {
    setQueue(openQueue);
    setDirection("all");
    const next = new URLSearchParams(params);
    next.delete("table_search");
    next.delete("mail_account");
    next.set("mail_folder", "all");
    setParams(next, { replace: true });
  }
  function changeSort(value?: string) {
    const next = new URLSearchParams(params);
    if (value) next.set("sort", value);
    else next.delete("sort");
    setParams(next);
  }
  const onTableChange: TableProps<InboxRow>["onChange"] = (_, __, changed, extra) => {
    if (extra.action !== "sort") return;
    const column = Array.isArray(changed) ? changed[0] : changed;
    changeSort(column?.order && column.columnKey ? `${column.order === "descend" ? "-" : ""}${column.columnKey}` : undefined);
  };

  const sorted = (key: DataColumn) => ({
    key, sorter: true,
    sortOrder: sort.column === key ? (sort.descending ? "descend" as const : "ascend" as const) : null,
  });
  const columns = (shown: DataColumn[]): (TableColumnType<InboxRow> & { key: DataColumn; title: string })[] => [
    { title: "From", ...sorted("from"), render: (_, r) => {
      const sent = r.direction === "outgoing";
      const name = r.sender_name || r.sender_address || r.received_from || "—";
      return (
        <div className="inbox-cell" title={[sent ? "Sent by you" : "", r.sender_name, r.sender_address].filter(Boolean).join(" · ")}>
          <span className="inbox-cell-line">{sent && <SendOutlined aria-hidden />}<span className="cell-ellipsis">{name}</span></span>
          <span className="inbox-cell-line inbox-cell-more"><span className="cell-ellipsis">
            {[sent && "Sent", r.sender_name && r.sender_address].filter(Boolean).join(" · ")}</span></span>
        </div>
      );
    } },
    { title: "Subject", ...sorted("subject"), render: (_, r) => {
      const more = [!shown.includes("sent") && shortDate(r.sent_at), !shown.includes("label") && r.label, !shown.includes("kind") && kindLabel(r.kind), r.is_synthetic && "synthetic"]
        .filter(Boolean).join(" · ");
      return (
        <div className="inbox-cell" title={`${subjectOf(r)}\n${r.original_filename}`}>
          <span className="inbox-cell-line">
            <span className="cell-ellipsis">{subjectOf(r)}</span>
            {r.has_attachments && <PaperClipOutlined aria-label="Has attachments" />}
          </span>
          {more && <span className="inbox-cell-line inbox-cell-more"><span className="cell-ellipsis">{more}</span></span>}
          {!shown.includes("flags") && <FlagBadges flags={r.flags} />}
        </div>
      );
    } },
    { title: "Sent", ...sorted("sent"), sortDirections: ["descend", "ascend", "descend"], render: (_, r) => (
      <span className="num" title={formatDateTime(r.sent_at, { seconds: true })}>{shortDate(r.sent_at) || "—"}</span>
    ) },
    { title: "Label", ...sorted("label"), render: (_, r) => {
      const code = approvedCodes(r)[0]?.code;
      return code ? <RefLink className="id" to={inProceeding(code, r)} title={`Open ${r.label} in ${code}`}>{r.label}</RefLink>
        : <span className="mono">{r.label}</span>;
    } },
    { title: "Kind", ...sorted("kind"), render: (_, r) => kindLabel(r.kind) },
    toFileView ? { title: "Suggested case", key: "suggested" as const, render: (_, r) => (
      <SuggestedCase row={r} hints={hints} filing={filing} onChoose={(id) => { setPart("message"); showRow(id, false, "sort"); }} />
    ) } : { title: "Cases", ...sorted("proceedings"), render: (_, r) => {
      const granted = approvedCodes(r);
      return granted.length ? (
        <span title={granted.map((g) => `${g.code}: ${g.purpose} · ${g.audience}`).join("\n")}>
          {[...new Set(granted.map((g) => g.code))].map((c, i) => (
            <Fragment key={c}>{i > 0 && ", "}<RefLink className="id" to={inProceeding(c, r)}>{c}</RefLink></Fragment>
          ))}
        </span>
      ) : <span className="muted">Not filed</span>;
    } },
    { title: "Flags", ...sorted("flags"), render: (_, r) => <FlagBadges flags={r.flags} dots /> },
    { title: "Added", ...sorted("added"), render: (_, r) => (
      <span className="num" title={formatDateTime(r.created_at, { seconds: true })}>{shortDate(r.created_at)}</span>
    ) },
  ];

  const toFile = data?.sort_counts?.unsorted;
  const list = (
    <InboxTable correspondence rows={rows} open={open} selectedId={selectedId} resetPage={`${query} ${search}`} onOpen={showRow}
      checked={checked} setChecked={setChecked} rowMenu={rowMenu} onPage={hints.onPage} columns={columns} loading={loading} onChange={onTableChange}
      compact={{ title: "Sender and subject", key: "message", render: (_, row) => <InboxMailRow row={row} selected={row.id === open?.id} suggested={hints.of(row.id)} /> }}
      label="Inbox items. Use the up and down arrow keys to move between items."
      empty={search ? <EmptyState title="No items match your search" actions={<Button onClick={() => change({ table_search: undefined })}>Clear the search</Button>} />
        : queue === "unsorted" && direction === "all" && !selectedFolder
          ? <EmptyState icon={<InboxOutlined />} title="No mail to file" actions={<Button onClick={() => setQueue("all")}>Show everything</Button>}>
              Emails and letters in no case yet wait here until you file them.
            </EmptyState>
          : <EmptyState title="Nothing matches" actions={filtered && <Button onClick={() => clearFilters()}>Show everything</Button>} />} />
  );
  const waitingRuns = syncRuns.data?.results.filter((run) => run.status !== "complete") ?? [];

  return (
    <Workspace
      id="correspondence-inbox"
      limits={{ right: { def: 430, min: 310 } }}
      reveal={{ right: bulk || ((beside || pane === "sort" || pane === "review") && open?.id) }}
      right={bulk || open ? {
        ...inboxMailSidebar({
          open, bulk, outlookFolder: folderPath, reader: beside,
          selectedRows: bulk ? rows.filter((r) => checked.includes(r.id)) : [],
          onDone: () => setChecked([]),
        }),
        ...(bulk ? {} : { activeTab: part === "details" ? part : beside ? "message" : "file", onTabChange: setPart, menu: open && rowMenu.itemsFor(open) }),
      } : undefined}
    >
      <PageHeader title="Mail" sub={toFile === undefined ? undefined
        : toFile ? `${toFile} ${toFile === 1 ? "message" : "messages"} in no case yet` : "Every message is in a case"} />
      <PageTabs>
        <ViewTabs label="Mail views" active={queue} controls="inbox-mail"
          tabs={SORT_QUEUES.map((q) => ({ ...q, count: data?.sort_counts?.[q.key] }))}
          onSelect={(key) => {
            setQueue(key as SortQueue);
            setChecked([]);
            if (params.has("message") || params.has("pane")) change({});
          }} />
      </PageTabs>
      <div className="inbox-bar">
        <FilterBar label="Mail filters"
          search={{ value: search, onChange: (value) => change({ table_search: value }), label: "Search correspondence", placeholder: "Search messages" }}
          pills={selectedFolder ? [{ key: "folder", text: `Folder: ${folderPath ?? "Outlook folder"}`, onRemove: () => selectFolder() }] : []}
          onClearAll={selectedFolder || search || direction !== "all" ? () => clearFilters(queue) : undefined}
          trailing={<>
            <span className="inbox-bar-lead">
              <PickMenu label="Direction" value={direction} options={DIRECTIONS} onChange={(v) => { setDirection(v); setChecked([]); }} />
              {folderAccounts.length > 0 && (
                <FilterPopover icon={<FolderOutlined aria-hidden />} label="Mail folder" open={choosingFolder} onOpenChange={setChoosingFolder}>
                  <OutlookInboxFolders accounts={folderAccounts} selected={selectedFolder} onSelect={selectFolder} />
                </FilterPopover>
              )}
            </span>
            <span className="muted num" role="status">{data ? (search ? `${rows.length} of ${source.length}` : `${source.length}`) : ""}</span>
            <MoreMenu label="More mail actions" selectedKeys={[`layout-${readerLayout}`, `sort-${sort.column}`]}
              items={[
                { key: "sort", label: "Sort by", icon: sort.descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />,
                  children: Object.entries(inboxSortLabels).filter(([key]) => key !== "status" && !(toFileView && key === "proceedings")).map(([key, label]) => ({
                    key: `sort-${key}`,
                    label: key === sort.column ? `${label} (${sort.descending ? "descending" : "ascending"})` : label,
                    onSelect: () => {
                      const descending = key === sort.column ? !sort.descending : key === "sent" || key === "added";
                      changeSort(`${descending ? "-" : ""}${key}`);
                    },
                  })) },
                { type: "divider" },
                ...(["right", "above"] as const).map((layout) => ({
                  key: `layout-${layout}`,
                  label: layout === "above" ? "Reader above the list" : "Reader on the right",
                  onSelect: () => {
                    setReaderLayout(layout);
                    saveInboxReaderLayout(username ?? "", layout);
                  },
                })),
              ]}>
              <DisplayIcon aria-hidden /> Display
            </MoreMenu>
          </>} />
      </div>
      {error && <Alert type="error" showIcon title={error.message} action={<Button size="small" onClick={() => refetch()}>Retry</Button>} />}
      {hints.failed && rows.length > 0 && (
        <div role="status" className="inbox-notice">
          Suggestions could not be loaded.
          <Button type="link" size="small" onClick={() => { void refetch(); hints.retry(); }}>Retry</Button>
        </div>
      )}
      {data && selectedId && !open && !bulk && !looking && (
        <div role="status" className="inbox-notice">
          Message {selectedId} is missing from {filtered ? "the filtered list" : "the loaded list"}.
          {filtered && <Button type="link" size="small" onClick={() => clearFilters()}>Clear filters</Button>}
        </div>
      )}
      {waitingRuns.map((run) => (
        <div key={run.id} role="status" className="inbox-notice">
          {run.status === "running"
            ? `${run.account_name} is syncing · ${run.folders_done} of ${run.folder_count} folders finished · ${run.imported_count} messages imported`
            : `${run.account_name} sync needs attention. Open Mail accounts for details.`}
        </div>
      ))}
      <div id="inbox-mail" className={`inbox-list${beside ? "" : " inbox-list--above"}`}>
        {!beside && <MailReader key="reader" open={open} />}
        {list}
        {bulk && (
          <div className="bulk-bar" role="group" aria-label="Selected messages">
            <span className="num">{checked.length} selected</span>
            <span>Choose their case in the panel</span>
            <Button type="text" onClick={() => setChecked([])}>Clear selection</Button>
          </div>
        )}
      </div>
      {beside && !bulk && <p className="inbox-foot">
        Mailboxes are connected in <RefLink to="/settings?section=mail-accounts">Settings → Mail accounts</RefLink>.
      </p>}
    </Workspace>
  );
}
