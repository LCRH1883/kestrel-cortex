import { DownloadOutlined, LeftOutlined } from "@ant-design/icons";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Empty, Grid, Input, Modal, Select, Space, Spin } from "antd";
import { useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { PanelSection, Toolbar } from "@caseorg/ui/shell/parts";
import { ReviewStamp } from "./ReviewStamp";
import { Reconciliation } from "./Reconciliation";
import "./documents.css";

export interface Entry {
  id: number; date: string; posting_date: string; account: string; description: string;
  direction: "debit" | "credit"; amount: string; currency: string; balance: string;
  source: string; version: number; generation: number; position: string; quote: string;
  page: number | null; anchor: number; reviewed_at: string; reviewer?: string | null; flags: string[];
}

const filterFields = [
  ["from_date", "From date", "date"], ["to_date", "To date", "date"],
  ["account", "Account (exact)", "text"], ["amount", "Amount (exact)", "text"],
] as const;

function TransactionFilters({ params, people, apply }: {
  params: URLSearchParams; people: History["people"]; apply: (data: FormData) => void;
}) {
  return <form className="an-pad" onSubmit={(event) => {
    event.preventDefault();
    apply(new FormData(event.currentTarget));
  }}>
    <Space orientation="vertical">
      {filterFields.map(([name, label, type]) => <label key={name}>{label}
        <Input name={name} type={type} size="small" defaultValue={params.get(name) ?? ""} />
      </label>)}
      <label>Reviewed person <select name="person" defaultValue={params.get("person") ?? ""}>
        <option value="">Anyone</option>
        {people.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
      </select></label>
      <Button size="small" htmlType="submit">Filter transactions</Button>
    </Space>
  </form>;
}

interface History {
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

function PrivateDownload({ data, path, refresh }: { data: History; path: string; refresh: () => void }) {
  const [preview, setPreview] = useState<string>();
  const save = useMutation({
    mutationFn: (token: string) => download(path, token),
    onSuccess: () => setPreview(undefined),
  });
  return <>
    <Button size="small" icon={<DownloadOutlined aria-hidden />} disabled={!data.preview}
      onClick={() => { save.reset(); setPreview(data.preview ?? undefined); }}>Private CSV</Button>
    <Modal open={!!preview} title="Download private transactions" okText="Download CSV"
      onCancel={() => { if (!save.isPending) setPreview(undefined); }}
      confirmLoading={save.isPending} onOk={() => { if (preview) save.mutate(preview); }}
      okButtonProps={{ disabled: preview !== data.preview || save.isError }}>
      <p>The file includes all {data.count} accepted transactions matching this filter, across all pages.
        It contains source quotations and may include privileged material. Keep it private.</p>
      {(save.error || preview !== data.preview) && <Alert type="error"
        title={save.error?.message ?? "The list changed. Review the updated transactions before downloading."}
        action={<Button onClick={() => { setPreview(undefined); refresh(); }}>Refresh</Button>} />}
    </Modal>
  </>;
}

export function AcceptedTransactions() {
  const { code = "" } = useParams();
  const [params, update] = useSearchParams();
  const narrow = Grid.useBreakpoint().md === false;
  const path = `proceedings/${encodeURIComponent(code)}/intelligence/transactions`;
  const version = params.get("version") ?? "";
  const before = params.get("before") ?? "";
  const filters = new URLSearchParams(params);
  filters.delete("view");
  const [reconcile, setReconcile] = useState(false);
  const [picked, setPicked] = useState<Entry[]>([]);
  const query = useQuery({
    queryKey: ["acceptedTransactions", code, filters.toString()],
    queryFn: ({ signal }) => api<History>(path + "?" + filters, { signal, cache: "no-store" }),
    retry: false, gcTime: 0,
  });
  const data = query.isError ? undefined : query.data;
  const go = (source: string, cursor?: number) => {
    const next = new URLSearchParams(params);
    if (source) next.set("version", source);
    else next.delete("version");
    if (cursor) next.set("before", String(cursor));
    else next.delete("before");
    update(next);
  };
  const left = data && <>
    <PanelSection title="Source document">
      <div className="an-pad"><Select aria-label="Source document" size="small" style={{ width: "100%" }}
        value={version} onChange={(v: string) => go(v)} showSearch={{ optionFilterProp: "label" }}
        options={[{ value: "", label: "All documents" }, ...data.sources.map((s) => ({
          value: String(s.id), label: s.label + " · v" + s.version,
        }))]} /></div>
    </PanelSection>
    <PanelSection title="Transaction filters">
      <TransactionFilters key={[...filterFields.map(([name]) => params.get(name)), params.get("person")].join("|")}
        params={params} people={data.people} apply={(form) => {
        const next = new URLSearchParams(params);
        next.delete("before");
        next.delete("decision");
        for (const name of [...filterFields.map(([name]) => name), "person"]) {
          const value = String(form.get(name) ?? "").trim();
          if (value) next.set(name, value);
          else next.delete(name);
        }
        update(next);
      }} />
      {params.has("decision") && <Button type="link" onClick={() => update({ view: "accepted" })}>Clear linked transaction</Button>}
    </PanelSection>
    {data.totals.map((t) => <PanelSection key={t.currency} title={t.currency} count={t.count}>
      <dl className="di-decision an-pad">
        <div><dt>Credits</dt><dd>{t.credits}</dd></div>
        <div><dt>Debits</dt><dd>{t.debits}</dd></div>
      </dl>
    </PanelSection>)}
  </>;
  return <Workspace id="accepted-transactions" limits={{ left: { def: 245 } }}
    left={narrow ? undefined : { title: "Accepted transactions", content: left }}>
    <Toolbar>
      <Button size="small" icon={<LeftOutlined aria-hidden />} onClick={() => update({})}>Document runs</Button>
      {data && !narrow && <strong>{data.count} accepted</strong>}
      <Button size="small" onClick={() => setReconcile(true)}>Reconcile invoices{picked.length ? ` (${picked.length} selected)` : ""}</Button>
      {data && <PrivateDownload key={code + filters} data={data} path={path} refresh={() => void query.refetch()} />}
    </Toolbar>
    <div className="an-body">
      {query.isPending && <Spin />}
      {query.error && <Alert type="error" title={query.error.message}
        action={<Button onClick={() => void query.refetch()}>Refresh</Button>} />}
      {narrow && <><h3 className="an-pad">Accepted transactions</h3>{left}</>}
      {data && data.count > data.limit && <Alert type="info" title="Filter by document for a smaller CSV." />}
      {data && !data.rows.length && <Empty description={before ? "End of the list." :
        "No accepted transactions for this selection."} />}
      {!!data?.rows.length && <table className="di-ledger" aria-label="Accepted transactions">
        <thead><tr><th>Date</th><th>Description</th><th>Amount</th><th>Source</th></tr></thead>
        <tbody>{data.rows.map((r) => <tr key={r.id}>
          <td data-label="Date">{r.date}
            {r.posting_date && <small>Posted {r.posting_date}</small>}</td>
          <td data-label="Description">{r.description || "No description"}
            {r.account && <small>Account {r.account}</small>}</td>
          <td data-label="Amount">{r.currency} {r.amount}
            <small>{r.direction}{r.balance && " · Balance " + r.balance}</small></td>
          <td data-label="Source">
            <RefLink to={readerUrl(code, r.source, r.version, r.page, { anchor: r.anchor })}>
              {r.source} · v{r.version} · {r.position}
            </RefLink>
            <small>Reading {r.generation} · “{r.quote}”</small>
            <ReviewStamp reviewer={r.reviewer} at={r.reviewed_at} />
            {r.flags.map((f) => <strong key={f}>{f}</strong>)}
            <div><Button size="small" aria-pressed={picked.some((row) => row.id === r.id)}
              disabled={picked.length >= 20 && !picked.some((row) => row.id === r.id)}
              onClick={() => setPicked((rows) => rows.some((row) => row.id === r.id)
                ? rows.filter((row) => row.id !== r.id) : [...rows, r])}>
              {picked.some((row) => row.id === r.id) ? "Remove selection" : "Select for reconciliation"}
            </Button></div>
          </td>
        </tr>)}</tbody>
      </table>}
      <div className="an-pad">
        {before && <Button size="small" onClick={() => go(version)}>Latest transactions</Button>}
        {data?.next && <Button size="small" onClick={() => go(version, data.next!)}>Older transactions</Button>}
      </div>
      {reconcile && <Reconciliation code={code} picked={picked} close={() => setReconcile(false)}
        onAllocate={() => setPicked([])} />}
    </div>
  </Workspace>;
}
