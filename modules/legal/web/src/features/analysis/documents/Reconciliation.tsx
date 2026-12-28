import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select, Space, Spin } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";
import { readerUrl } from "@caseorg/ui/links/urls";
import { getAnchor } from "@caseorg/viewers/pdf/types";
import type { Entry } from "./AcceptedTransactions";

type Source = Pick<Entry, "source" | "version" | "page" | "anchor" | "quote">;
type Invoice = Source & { id: number; reference: string; date: string; amount: string; currency: string };
type Candidate = Entry & { unallocated: string; reference_match: boolean; exact_amount: boolean; possible_duplicate: boolean };
type Allocation = { id: number; payment: Entry; amount: string; refund_of: number | null; undone_at: string | null };
type Detail = Invoice & {
  unallocated: string; history: Allocation[]; history_limited: boolean;
  candidates: Candidate[]; candidate_limit: number; candidates_limited: boolean; window_days: number;
  selected: (Entry & { unallocated: string })[];
};
type AllocationInput = { payment: number; amount: string; refund_of?: number };
type Preview = {
  preview: string; invoice: Invoice; before: string; after: string;
  entries: {
    payment: Entry; amount: string; before: string; after: string;
    refund_of: number | null; original_payment: Entry | null;
  }[];
};
const post = (data: unknown) => ({ method: "POST", body: JSON.stringify(data) });
const read = (signal: AbortSignal): RequestInit => ({ signal, cache: "no-store" });
const amountPattern = "\\d+(\\.\\d{1,4})?";

function SourceLink({ code, row }: { code: string; row: Source }) {
  return <RefLink to={readerUrl(code, row.source, row.version, row.page, { anchor: row.anchor })}>
    {row.source} · v{row.version}{row.page ? ` · p. ${row.page}` : ""}
  </RefLink>;
}

function InvoiceForm({ code, base, saved, cancel }: {
  code: string; base: string; saved: (row: Invoice) => void; cancel: () => void;
}) {
  const [link, setLink] = useState("");
  const [anchor, setAnchor] = useState<number>();
  const [confirmed, setConfirmed] = useState(false);
  const matched = /(?:^\s*|[?&]anchor=)([1-9]\d*)(?:\s*$|[&#])/.exec(link);
  const requested = matched && Number.isSafeInteger(Number(matched[1])) ? Number(matched[1]) : undefined;
  const preview = useQuery({
    queryKey: ["invoice-source", code, anchor], queryFn: () => getAnchor(code, anchor!),
    enabled: anchor != null, retry: false, gcTime: 0,
  });
  const save = useMutation({
    mutationFn: (form: FormData) => api<Invoice>(base, post({ ...Object.fromEntries(form), anchor, confirmed })),
    onSuccess: saved,
  });
  return <form onSubmit={(event) => {
    event.preventDefault();
    if (confirmed && preview.data?.alignment?.status === "resolved" && !save.isPending) {
      save.mutate(new FormData(event.currentTarget));
    }
  }}>
    <p>Select the invoice passage in Reader, copy its passage link, and paste it here.</p>
    <Space.Compact style={{ width: "100%" }}>
      <Input value={link} aria-label="Invoice passage link" placeholder="Reader passage link or anchor ID"
        onChange={(event) => { setLink(event.target.value); setAnchor(undefined); setConfirmed(false); }} />
      <Button loading={preview.isFetching} disabled={!requested} onClick={() => {
        if (anchor === requested) void preview.refetch();
        else setAnchor(requested);
      }}>Review passage</Button>
    </Space.Compact>
    {preview.error && <Alert type="error" title={preview.error.message} />}
    {!preview.isError && !preview.isFetching && preview.data && (preview.data.alignment?.status === "resolved"
      ? <blockquote><SourceLink code={code} row={{ source: preview.data.label, version: preview.data.version,
        page: preview.data.page_start, anchor: preview.data.id, quote: preview.data.quote }} />: {preview.data.quote}</blockquote>
      : <Alert type="warning" title="Choose a passage with verifiable text." />)}
    <Space wrap>
      <label>Invoice reference<Input name="reference" required minLength={3} maxLength={80} /></label>
      <label>Invoice date<Input name="date" type="date" required /></label>
      <label>Invoice amount<Input name="amount" required inputMode="decimal" pattern={amountPattern} /></label>
      <label>Currency<Input name="currency" placeholder="CAD" required pattern="[A-Z]{3}" maxLength={3} /></label>
      <label>Invoice type <select name="direction"><option value="debit">Payable</option>
        <option value="credit">Receivable</option></select></label>
    </Space>
    <p><Checkbox checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)}>
      I checked these invoice details against the cited passage.
    </Checkbox></p>
    {save.error && <Alert type="error" title={save.error.message} />}
    <Space><Button onClick={cancel} disabled={save.isPending}>Cancel</Button>
      <Button type="primary" htmlType="submit" loading={save.isPending}
        disabled={!confirmed || preview.isError || preview.isFetching || preview.data?.alignment?.status !== "resolved"}>
        Record reviewed invoice
      </Button></Space>
  </form>;
}

function AllocationReview({ code, detail, path, saved }: {
  code: string; detail: Detail; path: string; saved: () => Promise<void>;
}) {
  const [entries, setEntries] = useState<Record<number, AllocationInput>>({});
  const [confirm, setConfirm] = useState(false);
  const [undo, setUndo] = useState<Allocation>();
  const preview = useMutation({
    mutationFn: (rows: AllocationInput[]) => api<Preview>(`${path}/preview`, post({ entries: rows })),
  });
  const apply = useMutation({
    mutationFn: (token: string) => api(path, post({ confirmed: true, preview: token })),
    onSuccess: async () => { setEntries({}); resetPreview(); await saved(); },
    onError: () => { setConfirm(false); preview.reset(); },
  });
  const reverse = useMutation({
    mutationFn: (id: number) => api(`${path}/${id}/undo`, post({ confirmed: true })),
    onSuccess: async () => { setUndo(undefined); resetPreview(); await saved(); },
  });
  const suggestions = new Map(detail.candidates.map((row) => [row.id, row]));
  const rows = new Map([...detail.selected, ...detail.candidates].map((row) => [row.id, row]));
  const selected = Object.values(entries);
  const busy = preview.isPending || apply.isPending || reverse.isPending;
  const reviewed = preview.data;
  function resetPreview() {
    setConfirm(false);
    preview.reset();
    apply.reset();
  }
  const change = (row: Entry, value?: AllocationInput) => {
    resetPreview();
    setEntries((previous) => {
      const next = { ...previous };
      if (value) next[row.id] = value;
      else delete next[row.id];
      return next;
    });
  };
  const originals = detail.history.filter((row) => !row.undone_at && row.refund_of == null);
  return <>
    <p><SourceLink code={code} row={detail} />: {detail.quote}</p>
    <p><strong>{detail.currency} {detail.unallocated} unallocated</strong> of {detail.amount}.
      This is not a finding of non-payment.</p>
    <p>Suggestions check up to {detail.candidate_limit} accepted transactions within {detail.window_days} days
      of the invoice date. Select other transactions from the ledger, including refunds. Check any equal rows individually.</p>
    {detail.candidates_limited && <p>Some suggestions could not be checked within the review limits or source access.</p>}
    <form onSubmit={(event) => {
      event.preventDefault();
      if (selected.length && !busy) {
        resetPreview();
        preview.mutate(selected);
      }
    }}>
      <ul aria-label="Possible allocations">{Array.from(rows.values()).map((row) => {
        const candidate = suggestions.get(row.id);
        const entry = entries[row.id];
        return <li key={row.id}>
          <Checkbox checked={!!entry} disabled={(!entry && selected.length >= 20) || busy}
            onChange={(event) => change(row, event.target.checked ? { payment: row.id, amount: "" } : undefined)}>
            {formatDate(row.date)} · {row.description || "No description"} · {row.currency} {row.amount} {row.direction}
          </Checkbox>{" "}<SourceLink code={code} row={row} />
          <small> · {row.unallocated} unallocated
            {candidate?.reference_match && " · Same reference"}{candidate?.exact_amount && " · Same amount"}
            {candidate?.possible_duplicate && " · Check equal transactions separately"}</small>
          {entry && <div>
            <label>Amount to allocate <Input size="small" style={{ width: 120 }} value={entry.amount}
              inputMode="decimal" pattern={amountPattern} required disabled={busy}
              onChange={(event) => change(row, { ...entry, amount: event.target.value })} /></label>{" "}
            <Select aria-label="Refund of" placeholder="Ordinary payment" allowClear size="small" style={{ width: 230 }}
              disabled={busy} value={entry.refund_of} options={originals.map((allocation) => ({
                value: allocation.id, label: `Refund of ${formatDate(allocation.payment.date)} · ${allocation.amount} (#${allocation.id})`,
              }))} onChange={(refund_of) => change(row, { ...entry, refund_of })} />
          </div>}
        </li>;
      })}</ul>
      {!!selected.length && <Button htmlType="submit" disabled={busy} loading={preview.isPending}>Preview amounts</Button>}
    </form>
    {preview.error && <Alert type="error" title={preview.error.message} />}
    {apply.error && <Alert type="error" title={apply.error.message} />}
    {reviewed && <section aria-label="Allocation preview">
      <h4>Review amounts before confirming</h4>
      <p><SourceLink code={code} row={reviewed.invoice} />: {reviewed.invoice.quote}</p>
      <p>Invoice unallocated: {reviewed.invoice.currency} {reviewed.before} before, {reviewed.after} after.</p>
      <ul>{reviewed.entries.map((row) => <li key={row.payment.id}>
        {formatDate(row.payment.date)} · {row.payment.description || "No description"} · <SourceLink code={code} row={row.payment} />{" "}
        — {row.payment.currency} {row.amount} {row.refund_of == null ? "applied" : `refunded against #${row.refund_of}`}.
        Transaction unallocated: {row.before} before, {row.after} after.
        {row.original_payment && <> Original payment: <SourceLink code={code} row={row.original_payment} />.</>}
      </li>)}</ul>
      <Space wrap>
        <Checkbox checked={confirm} disabled={busy} onChange={(event) => setConfirm(event.target.checked)}>
          I reviewed the cited sources and the resulting balances.
        </Checkbox>
        <Button type="primary" disabled={!confirm || busy} loading={apply.isPending}
          onClick={() => apply.mutate(reviewed.preview)}>Confirm allocations</Button>
      </Space>
    </section>}
    <h4>Allocation and undo history</h4>
    {detail.history_limited && <p>Showing active allocations and the latest 50 visible undo entries.</p>}
    {!detail.history.length && <p>No allocations recorded for this invoice.</p>}
    <ul>{detail.history.map((row) => <li key={row.id}>
      #{row.id} · {formatDate(row.payment.date)} · {detail.currency} {row.amount}
      {row.refund_of == null ? " applied" : ` refunded against #${row.refund_of}`} · <SourceLink code={code} row={row.payment} />
      {row.undone_at ? ` · Undone ${formatDateTime(row.undone_at)}` :
        <Button size="small" type="link" disabled={busy}
          onClick={() => { reverse.reset(); setUndo(row); }}>Undo</Button>}
    </li>)}</ul>
    <Modal open={!!undo} title="Undo this allocation?" okText="Confirm undo"
      confirmLoading={reverse.isPending} onCancel={() => { if (!reverse.isPending) setUndo(undefined); }}
      onOk={() => { if (undo) reverse.mutate(undo.id); }}>
      <p>{undo && `${detail.currency} ${undo.amount} · ${formatDate(undo.payment.date)} · ${undo.payment.description}`}</p>
      <p>The original decision and its undo remain in the history.</p>
      {reverse.error && <Alert type="error" title={reverse.error.message} />}
    </Modal>
  </>;
}

export function Reconciliation({ code, picked, close, onAllocate }: {
  code: string; picked: Entry[]; close: () => void; onAllocate: () => void;
}) {
  const [selected, setSelected] = useState<number>();
  const [newInvoice, setNewInvoice] = useState(false);
  const [before, setBefore] = useState<number>();
  const base = `proceedings/${encodeURIComponent(code)}/intelligence/reconciliation`;
  const selection = new URLSearchParams(picked.map((row) => ["payment", String(row.id)]));
  const listing = useQuery({
    queryKey: ["reviewed-invoices", code, before], retry: false, gcTime: 0,
    queryFn: ({ signal }) => api<{ invoices: Invoice[]; next: number | null }>(
      `${base}${before ? `?before=${before}` : ""}`, read(signal)),
  });
  const detail = useQuery({
    queryKey: ["reviewed-invoice", code, selected, selection.toString()],
    enabled: !!selected && !newInvoice, retry: false, gcTime: 0,
    queryFn: ({ signal }) => api<Detail>(`${base}/${selected}?${selection}`, read(signal)),
  });
  const cache = useQueryClient();
  return <Modal open width={940} title="Reconcile reviewed transactions" onCancel={close}
    footer={<Button onClick={close}>Close</Button>}>
    <p>Records are private to this installation. Selecting a suggestion does not allocate funds.</p>
    {newInvoice ? <InvoiceForm code={code} base={base} cancel={() => setNewInvoice(false)}
      saved={(row) => {
        setSelected(row.id); setBefore(undefined); setNewInvoice(false);
        void cache.invalidateQueries({ queryKey: ["reviewed-invoices", code] });
      }} /> : <>
      {listing.error && <Alert type="error" title={listing.error.message} />}
      <Space wrap>
        <Select aria-label="Reviewed invoice" placeholder="Choose an invoice" value={selected}
          style={{ minWidth: 290 }} loading={listing.isFetching}
          options={(listing.isError ? [] : listing.data?.invoices ?? []).map((row) => ({
            value: row.id, label: `${row.reference} · ${formatDate(row.date)} · ${row.currency} ${row.amount}`,
          }))} onChange={setSelected} />
        <Button onClick={() => setNewInvoice(true)}>Add reviewed invoice</Button>
        {before && <Button onClick={() => setBefore(undefined)}>Latest invoices</Button>}
        {listing.data?.next && <Button onClick={() => setBefore(listing.data?.next ?? undefined)}>Older invoices</Button>}
      </Space>
      {selected && detail.isFetching && <p><Spin size="small" /> Loading cited sources…</p>}
      {detail.error && <Alert type="error" title={detail.error.message}
        action={<Button onClick={() => void detail.refetch()}>Refresh</Button>} />}
      {!detail.isFetching && !detail.isError && detail.data && <AllocationReview key={detail.data.id}
        code={code} detail={detail.data} path={`${base}/${selected}`}
        saved={async () => { onAllocate(); await detail.refetch(); }} />}
    </>}
  </Modal>;
}
