import { DownloadOutlined, FileTextOutlined, SwapOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Popover, Spin } from "antd";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { FilterBar, type FacetField } from "@caseorg/ui/lists/FilterBar";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { EmptyState, PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { FoundHeader } from "./FoundHeader";
import { money, signed } from "./money";
import { ReviewStamp } from "./ReviewStamp";
import { Reconciliation } from "./Reconciliation";
import { TransactionResearchSummary } from "./TransactionResearchSummary";

export interface Entry {
  id: number; date: string; posting_date: string; account: string; description: string;
  direction: "debit" | "credit"; amount: string; currency: string; balance: string;
  source: string; version: number; generation: number; position: string; quote: string;
  page: number | null; anchor: number; reviewed_at: string; reviewer?: string | null; flags: string[];
}

const valueFields = [
  ["from_date", "From date", "date"], ["to_date", "To date", "date"],
  ["account", "Account (exact)", "text"], ["amount", "Amount (exact)", "text"],
] as const;
const PICK_LIMIT = 20;

/** The filters that are typed, not chosen: dates, account and amount. */
function ValueFilters({ params, apply }: { params: URLSearchParams; apply: (data: FormData) => void }) {
  return <form className="di-values" onSubmit={(event) => {
    event.preventDefault();
    apply(new FormData(event.currentTarget));
  }}>
    {valueFields.map(([name, label, type]) => <label key={name}>{label}
      <Input name={name} type={type} size="small" defaultValue={params.get(name) ?? ""} />
    </label>)}
    <Button size="small" type="primary" htmlType="submit">Filter transactions</Button>
  </form>;
}

const place = (r: Entry) => (r.page ? `${r.source}, p. ${r.page}` : r.source);
const link = (code: string, r: Entry) => readerUrl(code, r.source, r.version, r.page, { anchor: r.anchor });

function TransactionDetails({ code, row }: { code: string; row: Entry }) {
  const navigate = useNavigate();
  return <div className="di-item">
    <div className="di-item-line"><span className="muted">{formatDate(row.date, row.date)}</span><StatusChip tone="ok">Accepted</StatusChip></div>
    <h2>{row.description || "No description"}</h2>
    <div className="di-amount num"><strong>{signed(row.amount, row.direction)}</strong> {row.currency}</div>
    <Button block icon={<FileTextOutlined aria-hidden />} onClick={() => navigate(link(code, row))}>
      {row.page ? `Open page ${row.page}` : "Open source"}</Button>
    <PanelSection title="As read from the statement">
      <div className="di-quote">{row.quote}</div>
      <div className="di-quote-source"><RefLink to={link(code, row)}>{row.source} · v{row.version} · {row.position}</RefLink></div>
    </PanelSection>
    <PanelSection title="Details">
      <PropertyList>
        <Prop label="Date">{formatDate(row.date, row.date)}</Prop>
        {row.posting_date && <Prop label="Posted">{formatDate(row.posting_date, row.posting_date)}</Prop>}
        <Prop label="Direction">{row.direction === "debit" ? "Money out (debit)" : "Money in (credit)"}</Prop>
        {row.account && <Prop label="Account">{row.account}</Prop>}
        {row.balance && <Prop label="Balance after">{money(row.balance)}</Prop>}
        <Prop label="Reading">{row.generation}</Prop>
        {!!row.flags.length && <Prop label="Marks">{row.flags.map((f) => <StatusChip key={f} tone="warn">{f}</StatusChip>)}</Prop>}
      </PropertyList>
    </PanelSection>
    <PanelSection title="Decision"><div className="an-pad"><ReviewStamp reviewer={row.reviewer} at={row.reviewed_at} /></div></PanelSection>
  </div>;
}

export interface History {
  rows: Entry[]; next: number | null; count: number; preview: string | null; limit: number;
  sources: { id: number; label: string; version: number }[];
  people: { id: number; name: string }[];
  totals: { currency: string; count: number; debits: string; credits: string }[];
}

async function download(path: string, preview: string) {
  const response = await fetch(apiUrl(path + "/csv"), {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRFToken": csrfHeader() },
    body: JSON.stringify({ preview }),
  });
  if (!response.ok || !response.headers.get("content-type")?.startsWith("text/csv")) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.detail || "Download unavailable. Refresh and check source access.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = "private-transactions.csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Asks before saving the private CSV; it opens with the list's `preview` token and closes when that list changes. */
function PrivateDownload({ data, path, refresh, close }: { data: History; path: string; refresh: () => void; close: () => void }) {
  const [preview] = useState(data.preview);
  const save = useMutation({
    mutationFn: (token: string) => download(path, token),
    onSuccess: close,
  });
  return <Modal open title="Download private transactions" okText="Download CSV"
      onCancel={() => { if (!save.isPending) close(); }}
      confirmLoading={save.isPending} onOk={() => { if (preview) save.mutate(preview); }}
      okButtonProps={{ disabled: preview !== data.preview || save.isError }}>
      <p>The file includes all {data.count} accepted transactions matching this filter, across all pages.
        It contains source quotations and may include privileged material. Keep it private.</p>
      {(save.error || preview !== data.preview) && <Alert type="error"
        title={save.error?.message ?? "The list changed. Review the updated transactions before downloading."}
        action={<Button onClick={() => { close(); refresh(); }}>Refresh</Button>} />}
    </Modal>;
}

/** Transactions accepted from statements: one filter bar, a table with totals, the chosen one at the right. */
export function AcceptedTransactions() {
  const queryClient = useQueryClient();
  const { code = "" } = useParams();
  const [params, update] = useSearchParams();
  const path = `proceedings/${encodeURIComponent(code)}/intelligence/transactions`;
  const before = params.get("before") ?? "";
  const filters = new URLSearchParams();
  for (const name of ["version", "before", "decision", "person", ...valueFields.map(([key]) => key)]) {
    const value = params.get(name);
    if (value) filters.set(name, value);
  }
  const [reconcile, setReconcile] = useState(false);
  const [saving, setSaving] = useState(false);
  const [values, setValues] = useState(false);
  const [picked, setPicked] = useState<Entry[]>([]);
  const [openId, setOpenId] = useState<number>();
  const [tab, setTab] = useState("transaction");
  const query = useQuery({
    queryKey: ["acceptedTransactions", code, filters.toString()],
    queryFn: ({ signal }) => api<History>(path + "?" + filters, { signal, cache: "no-store" }),
    retry: false, gcTime: 0,
  });
  const data = query.isError ? undefined : query.data;
  const selected = data?.rows.find((r) => r.id === openId) ?? data?.rows[0];
  /** Change filters; the page and a linked transaction do not outlive them. */
  const change = (patch: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params);
    next.set("view", "accepted");
    next.delete("before");
    next.delete("decision");
    for (const [key, value] of Object.entries(patch)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    update(next);
  };
  const goPage = (cursor?: number) => {
    const next = new URLSearchParams(params);
    if (cursor) next.set("before", String(cursor));
    else next.delete("before");
    update(next);
  };
  const fields: FacetField[] = data ? [
    { key: "version", label: "Source document", multiple: false,
      options: data.sources.map((s) => ({ value: String(s.id), label: `${s.label} · v${s.version}` })) },
    { key: "person", label: "Reviewed person", multiple: false,
      options: data.people.map((p) => ({ value: String(p.id), label: p.name })) },
  ] : [];
  const one = (key: string) => (params.get(key) ? [params.get(key)!] : []);
  const pills = [
    ...valueFields.filter(([name]) => params.get(name)).map(([name, label, type]) => ({
      key: name, text: `${label}: ${type === "date" ? formatDate(params.get(name)!) : params.get(name)}`,
      onRemove: () => change({ [name]: undefined }),
    })),
    ...(params.has("decision") ? [{ key: "decision", text: "Linked transaction", onRemove: () => update({ view: "accepted" }) }] : []),
  ];
  const move = (key: string) => {
    const rows = data?.rows ?? [];
    const next = rows[rows.findIndex((r) => r.id === selected?.id) + (key === "ArrowDown" ? 1 : -1)];
    if (!next) return;
    setOpenId(next.id);
    document.getElementById(`transaction-row-${next.id}`)?.focus();
  };
  const single = data?.totals.length === 1 ? data.totals[0].currency : "";
  const isPicked = (r: Entry) => picked.some((row) => row.id === r.id);
  const full = picked.length >= PICK_LIMIT;
  const toggle = (r: Entry) => setPicked((rows) => rows.some((row) => row.id === r.id) ? rows.filter((row) => row.id !== r.id) : [...rows, r]);

  return <Workspace id="accepted-transactions" limits={{ right: { def: 348, min: 300 } }} reveal={{ right: openId }}
    right={data ? { label: "Transaction and totals", activeTab: selected ? tab : "totals", onTabChange: setTab, tabs: [
      ...(selected ? [{ key: "transaction", label: "Transaction", children: <TransactionDetails code={code} row={selected} /> }] : []),
      { key: "totals", label: "Totals", name: "Research totals and coverage",
        children: <TransactionResearchSummary code={code} path={path} filters={filters} /> },
    ] } : undefined}>
    <FoundHeader code={code} tab="accepted"
      actions={<Button onClick={() => setReconcile(true)}>Match to invoices{picked.length ? ` (${picked.length} selected)` : ""}</Button>}
      more={[{ key: "csv", label: "Private CSV", icon: <DownloadOutlined />, disabled: !data?.preview,
        reason: data && data.count > data.limit ? "Filter by document for a smaller CSV" : "No transactions to download",
        onSelect: () => setSaving(true) }]} />
    <FilterBar label="Transaction filters" fields={fields} value={{ version: one("version"), person: one("person") }}
      onChange={(next, key) => change({ [key]: next[key]?.[0] })} pills={pills} onClearAll={() => update({ view: "accepted" })}
      trailing={<>
        {data && <span className="muted num" role="status">{data.count} accepted</span>}
        <Popover trigger="click" placement="bottomRight" open={values} onOpenChange={setValues} destroyOnHidden
          content={<ValueFilters params={params} apply={(form) => {
            change(Object.fromEntries(valueFields.map(([name]) => [name, String(form.get(name) ?? "").trim() || undefined])));
            setValues(false);
          }} />}>
          <Button size="small" type="text">Dates and amounts</Button>
        </Popover>
      </>} />
    <div className="an-body" id="found-content">
      {query.isPending && <Spin />}
      {query.error && <Alert type="error" title={query.error.message}
        action={<Button onClick={() => void query.refetch()}>Refresh</Button>} />}
      {data && data.count > data.limit && <Alert type="info" title="Filter by document for a smaller CSV." />}
      {data && !data.rows.length && <EmptyState icon={<FileTextOutlined />} title={before ? "End of the list"
        : filters.size ? "No accepted transactions for this selection" : "No accepted transactions yet"}>
        {!before && !filters.size && "Accept rows under Recent runs."}</EmptyState>}
      {!!data?.rows.length && <table className="di-ledger" aria-label="Accepted transactions">
        <thead><tr><th className="di-check"><span className="sr-only">Select</span></th><th>Date</th><th>Description</th>
          <th className="num">Amount{single && `, ${single}`}</th><th className="di-aside">Source</th><th>Status</th></tr></thead>
        <tbody>{data.rows.map((r) => <tr key={r.id} className={r.id === selected?.id ? "is-selected" : undefined}
          onClick={() => { setOpenId(r.id); setTab("transaction"); }}>
          <td className="di-check" onClick={(event) => event.stopPropagation()}>
            <Checkbox aria-label="Select for reconciliation" checked={isPicked(r)} disabled={full && !isPicked(r)}
              title={full && !isPicked(r) ? `At most ${PICK_LIMIT} at once` : undefined} onChange={() => toggle(r)} /></td>
          <td data-label="Date">{formatDate(r.date, r.date)}</td>
          <td data-label="Description"><button type="button" className="di-open" id={`transaction-row-${r.id}`}
            aria-current={r.id === selected?.id || undefined}
            onKeyDown={(event) => {
              if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
              event.preventDefault();
              move(event.key);
            }}>{r.description || "No description"}</button>
            {r.flags.map((f) => <strong key={f}>{f}</strong>)}</td>
          <td data-label="Amount" className="num" title={r.direction}>{signed(r.amount, r.direction)}{!single && ` ${r.currency}`}</td>
          <td data-label="Source" className="di-aside"><RefLink to={link(code, r)} title={r.position}>{place(r)}</RefLink></td>
          <td data-label="Status"><StatusChip tone="ok">Accepted</StatusChip></td>
        </tr>)}</tbody>
      </table>}
      {(before || data?.next) && <div className="di-pages">
        {before && <Button size="small" onClick={() => goPage()}>Latest transactions</Button>}
        {data?.next && <Button size="small" onClick={() => goPage(data.next!)}>Older transactions</Button>}
      </div>}
      {!!picked.length && <div className="bulk-bar" role="group" aria-label="Selected transactions">
        <b className="num">{picked.length} selected</b>
        <Button size="small" icon={<SwapOutlined aria-hidden />} onClick={() => setReconcile(true)}>Match to invoices</Button>
        <Button size="small" onClick={() => setPicked([])}>Clear</Button>
      </div>}
    </div>
    {!!data?.totals.length && <div className="di-foot" role="group" aria-label="Totals">
      {data.totals.map((t) => <span key={t.currency}>
        <strong>{t.currency}, {t.count} {t.count === 1 ? "row" : "rows"}</strong>
        <span>Money in <b className="num">{money(t.credits)}</b></span>
        <span>Money out <b className="num">{money(t.debits)}</b></span>
      </span>)}
    </div>}
    {saving && data && <PrivateDownload data={data} path={path} refresh={() => void query.refetch()} close={() => setSaving(false)} />}
    {reconcile && <Reconciliation code={code} picked={picked} close={() => setReconcile(false)}
      onAllocate={() => {
        setPicked([]);
        void queryClient.invalidateQueries({ queryKey: ["transactionResearchSummary", path] });
      }} />}
  </Workspace>;
}
