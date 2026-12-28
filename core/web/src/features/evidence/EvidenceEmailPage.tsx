import { CopyOutlined, DownloadOutlined, ExportOutlined, FileOutlined, LinkOutlined, LockOutlined,
  MailOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button } from "antd";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, fileUrl } from "@caseorg/api-client/api";
import { correspondenceUrl, evidenceEmailUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { useListSetting } from "@caseorg/ui/lists/useListSetting";
import { useListTools } from "@caseorg/ui/lists/useListTools";
import { FilterBar } from "@caseorg/ui/lists/FilterBar";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { reportedDate } from "../correspondence/types";
import { keepOpenRow } from "../keepOpenRow";
import { useEvidenceTabs } from "./EvidenceDetailDrawer";
import {
  addresses, selectionKey, sentDay, subject, threadCount, threadRows, type EmailTab, type EvidenceEmail,
} from "./evidenceEmail";
import { EvidenceEmailActions } from "./EvidenceEmailActions";
import { EvidenceEmailReader } from "./EvidenceEmailReader";
import { EvidenceEmailTable } from "./EvidenceEmailTable";
import { absolute, copyText, openInNewTab, setImportanceItem } from "./evidenceMenus";
import { IMPORTANCE } from "./evidenceFlags";
import { SetImportanceDialog } from "./SetImportanceDialog";
import { useEvidenceFlagBatch } from "./useEvidenceFlags";
import { saveFile } from "../downloads/saveFile";
import { OPEN_NEW } from "../settings/newWindow";
import "./evidence.css";
import "./evidenceEmail.css";

// Sorted and filtered by the sender's own clock, as sent; "3 May 2024" is found as well as "2024-05-03".
const sent = (item: EvidenceEmail) => `${reportedDate(item.sent_at_reported, item.sent_at_raw)} ${sentDay(item)}`;

/** Email evidence: view tabs and one filter bar over the list (centre) · the open email and its details (right). */
export function EvidenceEmailPage() {
  const { code = "", label } = useParams();
  return <CaseEmail key={code} code={code} label={label} />;
}

function CaseEmail({ code, label }: { code: string; label?: string }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const endpoint = `proceedings/${encodeURIComponent(code)}/evidence-emails`;
  const base = evidenceEmailUrl(code);
  const key = ["evidence", code, "email-inbox"];
  const inbox = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api<{ count: number; results: EvidenceEmail[] }>(endpoint, { signal }),
  });
  const [search, setSearch] = useListSetting("email-search", "");
  const [grouped, setGrouped] = useListSetting("email-threads", true);
  const [withFiles, setWithFiles] = useState(false);
  const view: EmailTab = withFiles ? "attachments" : grouped ? "threads" : "all";
  const [checked, setChecked] = useState<string[]>([]);
  const [term, setTerm] = useState(search.trim());
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);
  const matches = useQuery({
    queryKey: [...key, "search", term],
    enabled: !!term && inbox.isSuccess,
    queryFn: ({ signal }) => api<{ results: EvidenceEmail[] }>(endpoint + "?q=" + encodeURIComponent(term), { signal }),
  });
  const pending = !!search.trim() && (search.trim() !== term || matches.isPending);
  const [tab, setTab] = useState("message");
  const { message } = App.useApp();
  const [rating, setRating] = useState<string>();
  const flags = useEvidenceFlagBatch(code, { kind: "file" }, inbox.isSuccess && inbox.data.results.length > 0);
  const fileFlags = new Map(flags.data?.map(flag => [flag.label, flag]));
  const source = inbox.isSuccess ? inbox.data.results : [];
  const found = new Set(matches.isSuccess ? matches.data.results.map(selectionKey) : []);
  const inView = withFiles ? source.filter(r => r.attachment_count) : source;
  const tools = useListTools(search.trim() ? inView.filter(r => found.has(selectionKey(r))) : inView, {
    Sent: sent, From: r => addresses(r.from), To: r => addresses(r.to),
    Subject: subject, Number: r => r.label, Attachments: r => r.attachment_count,
    Status: r => r.parse_status, Flags: r => r.flags.map(flag => flag.label).join(" "),
  }, "evidence emails");
  const visible = keepOpenRow(source, tools.rows, row => row.label === label);
  const pinned = visible !== tools.rows;
  const rows = threadRows(visible, view === "threads");
  const picks = new Set(checked);
  const selected = rows.filter(r => !(pinned && r.label === label) && picks.has(selectionKey(r)));
  useEffect(() => {
    if (!pending && selected.length !== checked.length) setChecked(selected.map(selectionKey));
  }, [pending, selected, checked.length]);
  const current = label ? rows.find(r => r.label === label) : rows[0];
  const conversation = current && current.thread_count > 1
    ? source.filter(r => r.thread_id === current.thread_id).reverse() : [];
  const { tabs } = useEvidenceTabs(code, current?.label, () => {
    void client.invalidateQueries({ queryKey: ["evidence", code] });
    navigate(base, { replace: true });
  });
  const open = (row: EvidenceEmail, replace = false) =>
    navigate(evidenceEmailUrl(code, row.label), { replace });
  const openTab = (row: EvidenceEmail, next: string) => { open(row); setTab(next); };
  // The same actions as an evidence file's row menu, where they apply to an email.
  const rowItems = (row: EvidenceEmail): ContextMenuItem[] => [
    { key: "open-tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(evidenceEmailUrl(code, row.label)) },
    { key: "files", label: "Open in Evidence files", icon: <FileOutlined />, onSelect: () => navigate(evidenceUrl(code, row.label)) },
    ...(row.source_label ? [{ key: "source", label: `Open source email ${row.source_label}`, icon: <MailOutlined />,
      onSelect: () => navigate(correspondenceUrl(code, row.source_label!)) }] : []),
    { key: "download", label: "Download original", icon: <DownloadOutlined />,
      onSelect: () => saveFile(`${fileUrl(code, row.label, row.version)}&download=1`) },
    { type: "divider" },
    setImportanceItem(() => setRating(row.label), flags.isSuccess),
    { key: "review", label: "Privilege and review", icon: <LockOutlined />, onSelect: () => openTab(row, "review") },
    { key: "uses", label: "Where it is used", icon: <LinkOutlined />, onSelect: () => openTab(row, "uses") },
    { type: "divider" },
    { key: "copy-label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(message, row.label, "Label") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />,
      onSelect: () => copyText(message, absolute(evidenceEmailUrl(code, row.label)), "Link") },
  ];
  const importance = (item: string) => {
    const flag = fileFlags.get(item);
    return flag?.importance ? IMPORTANCE[flag.importance] : undefined;
  };
  const filtered = !!search.trim() || tools.active;
  const clearAll = () => {
    setSearch("");
    tools.clearFilters();
  };
  const clear = <Button size="small" type="link" onClick={clearAll}>Clear filters</Button>;
  const openView = (next: string) => {
    setWithFiles(next === "attachments");
    if (next !== "attachments") setGrouped(next === "threads");
  };
  const empty = inbox.isError || (matches.isError && search.trim()) ? null : source.length ? (
    <EmptyState title={filtered ? "No matching emails" : "No emails with attachments"}
      actions={filtered && <Button onClick={clearAll}>Clear filters</Button>} />
  ) : (
    <EmptyState title="No email evidence in this case" actions={
      <Button type="primary" onClick={() => navigate(`/c/${code}/correspondence`)}>Open correspondence</Button>}>
      Open an email in Correspondence and use Send to → Evidence (a copy).
    </EmptyState>
  );
  return (
    <Workspace id="evidence-emails" limits={{ right: { def: 400, min: 320 } }}
      reveal={{ right: label }}
      right={current ? { label: "Evidence details", activeTab: tab, onTabChange: setTab, menu: rowItems(current),
        popOut: { kind: "evidence-email", code, id: current.label },
        tabs: [{ key: "message", label: "Message", children: (
          <EvidenceEmailReader key={current.label} code={code} row={current} endpoint={endpoint} conversation={conversation}
            rating={importance(current.label) && <span className="ev-importance-rating">{importance(current.label)}</span>} />
        ) }, ...tabs] } : undefined}>
      <PageHeader title="Email" sub={inbox.isSuccess && `${source.length} ${source.length === 1 ? "email" : "emails"} kept as evidence`}
        actions={!!source.length && <Button onClick={() => navigate(`/c/${code}/correspondence`)}>Open correspondence</Button>} />
      <PageTabs>
        <ViewTabs label="Email views" controls="email-list" active={view} onSelect={openView} tabs={[
          { key: "all", label: "All", count: inbox.isSuccess ? source.length : undefined },
          { key: "threads", label: "Threads", title: "Emails of one conversation stand together",
            count: inbox.isSuccess ? threadCount(source) : undefined },
          { key: "attachments", label: "With attachments",
            count: inbox.isSuccess ? source.filter(r => r.attachment_count).length : undefined },
        ]} />
      </PageTabs>
      <FilterBar label="Email filters"
        search={{ value: search, onChange: setSearch, label: "Search evidence emails", placeholder: "Search emails and file names" }}
        onClearAll={filtered ? clearAll : undefined}
        trailing={<>
          <span className="muted num" role="status">
            {pending ? "Searching…" : `${tools.rows.length === inView.length ? "" : `${tools.rows.length} of `}${inView.length} ${
              inView.length === 1 ? "email" : "emails"}`}
          </span>
          {tools.controls}
        </>} />
      {inbox.isError && <Alert type="error" showIcon title="Could not load email evidence" description={inbox.error.message} />}
      {matches.isError && search.trim() && <Alert type="error" title="Email search failed" description={matches.error.message} />}
      {!pending && pinned && <div className="ev-outside" role="status">{label} is shown outside the current filters. {clear}</div>}
      {label && inbox.isSuccess && !pending && !current && <Alert type="warning" showIcon title="This email is unavailable in this case."
        action={<Button size="small" onClick={() => navigate(base)}>All emails</Button>} />}
      <EvidenceEmailTable code={code} rows={rows} current={current} threads={view === "threads"} loading={inbox.isPending || pending}
        empty={empty} checked={checked} pinned={pinned ? label : undefined} all={tools.rows} onCheck={setChecked}
        onOpen={open} heading={tools.heading} rating={importance} menuFor={rowItems}>
        {!!selected.length && !pending && <div className="bulk-bar" role="group" aria-label="Selected emails">
          <EvidenceEmailActions code={code} rows={selected} onClear={() => setChecked([])} />
        </div>}
      </EvidenceEmailTable>
      {rating && <SetImportanceDialog key={rating} code={code} label={rating} flag={fileFlags.get(rating)}
        onClose={() => setRating(undefined)} />}
    </Workspace>
  );
}
