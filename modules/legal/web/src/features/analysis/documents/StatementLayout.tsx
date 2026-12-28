import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, InputNumber, Modal, Select, Spin } from "antd";
import { Fragment, useRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { newRequestId } from "@caseorg/core-web/features/evidence/importQueue";
import "./documents.css";

const fields = {
  date: "Transaction date", posting_date: "Posting date", description: "Description",
  debit: "Debit", credit: "Credit", amount: "Single amount", account: "Account",
  balance: "Balance", currency: "Currency", type: "Debit or credit word",
};
type Field = keyof typeof fields;
interface Options {
  name?: string; header_row?: number; date_order?: string; currency?: string;
  account_ref?: string; period_start?: string; period_end?: string;
  convention?: string; opening?: string; closing?: string;
  mapping?: Partial<Record<Field, number>>; pdf?: { crop?: number[]; columns?: number[] };
}
export interface StatementSource {
  id: number; label: string; version: number; kind: string; state: string; stale: boolean; processed: number;
  reason: string; can_retry?: boolean; generation: number | null; flags: { label: string }[]; options: Options;
  review?: { total: number; reviewed: number } | null;
  missing_periods?: { start: string; end: string }[];
  balance?: { status: string; credit?: string; debit?: string; residual?: string; currency?: string;
    accepted?: number; unreviewed?: number };
}
interface Sample {
  locator: string; row: number; kind: string; cells: string[];
  page?: number; outside?: boolean; uncertain?: boolean; clipped?: boolean; gap?: boolean;
}
interface Preview { sample: Sample[]; templates: Options[] }
interface Props { code: string; url: string; source: StatementSource; onOpen: (id: string) => void }

const percent = (v?: number[]) => v?.map((x) => Number((x * 100).toFixed(5))).join(", ") ?? "";
function coordinates(text: string) {
  const parts = text.split(",").map((v) => v.trim());
  if (parts.some((v) => !/^(?:\d*\.)?\d+$/.test(v) || Number(v) > 100))
    throw new Error("Enter comma-separated page percentages between 0 and 100.");
  return parts.map((v) => Number(v) / 100);
}

export function StatementLayout(props: Props) {
  const [visible, setVisible] = useState(false);
  return <>
    <Button size="small" onClick={() => setVisible(true)}>Adjust layout</Button>
    {visible && <Dialog {...props} close={() => setVisible(false)} />}
  </>;
}

function Dialog({ code, url, source, onOpen, close }: Props & { close: () => void }) {
  const [form, set] = useState<Options>(source.options);
  const [crop, setCrop] = useState(percent(form.pdf?.crop));
  const [columns, setColumns] = useState(percent(form.pdf?.columns));
  const qc = useQueryClient();
  const key = useRef({ body: "", id: "" });
  const query = useQuery({ queryKey: ["statementLayout", code, source.id], gcTime: 0, retry: false,
    queryFn: () => api<Preview>(url + "/layout/" + source.id) });
  const run = useMutation({
    mutationFn: async () => {
      const { label, version } = source;
      const options: Options = { ...form, pdf: undefined };
      if (source.kind === "pdf" && (crop || columns)) {
        options.pdf = { crop: crop ? coordinates(crop) : undefined, columns: columns ? coordinates(columns) : undefined };
      }
      if (!options.mapping || !Object.keys(options.mapping).length) delete options.mapping;
      else if (options.mapping.date === undefined ||
        [options.mapping.debit, options.mapping.credit, options.mapping.amount].every((v) => v === undefined))
        throw new Error("Map a transaction date and at least one amount column.");
      const sources = [{ label, version, options }];
      const body = JSON.stringify(sources);
      if (key.current.body !== body) key.current = { body, id: newRequestId() };
      return api<{ id: string }>(`proceedings/${code}/intelligence/jobs`, {
        method: "POST", body: JSON.stringify({ request_id: key.current.id, sources }),
      });
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["documentJobs", code] }); },
  });
  const sample = query.data?.sample ?? [];
  const templates = query.data?.templates ?? [];
  const selectedHeader = sample.find((r) => !r.outside && (form.header_row ? r.row === form.header_row : r.kind === "header"));
  const width = Math.max(0, ...sample.map((r) => r.cells.length));
  const patch = (next: Options) => set((prev) => ({ ...prev, ...next }));
  const load = (next: Options) => {
    set(next);
    setCrop(percent(next.pdf?.crop));
    setColumns(percent(next.pdf?.columns));
  };
  return <Modal open title={`Statement layout · ${source.label} · v${source.version}`} width={820}
    okText="Analyze with layout" onOk={() => run.mutate(undefined, {
      onSuccess: ({ id }) => { close(); onOpen(id); },
    })} onCancel={() => { if (!run.isPending) close(); }} confirmLoading={run.isPending}
    okButtonProps={{ disabled: !query.isSuccess }} cancelButtonProps={{ disabled: run.isPending }}
    closable={!run.isPending} mask={{ closable: false }}>
    {query.isLoading && <Spin />}
    {query.error && <Alert type="error" title={query.error.message} />}
    {query.isSuccess && <div className="di-layout">
      <div className="di-fields">
        <label>Reuse layout<Select placeholder="Choose a saved layout" value={undefined}
          options={templates.map((t, i) => ({ label: t.name, value: i }))}
          disabled={!templates.length} onChange={(i: number) => load(templates[i])} /></label>
        <label>Save layout as<Input maxLength={60} placeholder="Optional name" value={form.name ?? ""}
          onChange={(e) => patch({ name: e.target.value || undefined })} /></label>
        <Button onClick={() => load({})}>Reset to automatic</Button>
      </div>
      <div>Sample from reading {source.generation}. Changes create a separate run for this document.
        Saved layouts omit account references, periods and balances.</div>
      {!sample.some((r) => !r.outside) &&
        <Alert type="info" title="No table detected. Check the source and adjust the boundaries." />}
      {sample.some((r) => r.uncertain) && <Alert type="warning" showIcon
        title="Check the marked rows for wrapped text, merged cells or words crossing a column divider." />}
      {sample.length > 0 && <div className="di-sample" tabIndex={0}>
        <table aria-label="Statement sample"><thead><tr><th>Source row</th><th>Type</th>
          {Array.from({ length: width }, (_, i) => <th key={i}>{i + 1}</th>)}</tr></thead>
          <tbody>{sample.map((r, idx) => <Fragment key={r.locator}>
            {r.gap && <tr><td colSpan={width + 2}>More rows omitted from this sample</td></tr>}
            {r.page && (r.gap || r.page !== sample[idx - 1]?.page) &&
              <tr className="di-sample-page"><th colSpan={width + 2}>Page {r.page}</th></tr>}
            <tr aria-selected={selectedHeader === r}>
              <td>{r.outside ? "Outside table" :
                <Button type="link" size="small" title="Use this header row" onClick={() => patch({ header_row: r.row })}>
                  {r.locator}</Button>}</td>
              <td>{r.kind}{r.uncertain && <strong> · Check</strong>}{r.clipped && " · Shortened"}</td>
              {r.cells.map((c, i) => <td key={i} colSpan={r.outside ? width : 1}>{c}</td>)}
            </tr>
          </Fragment>)}</tbody>
        </table>
      </div>}
      {source.kind === "pdf" && <>
        <strong>Page boundaries</strong>
        <div>Use percentages of the full page measured from the top left. Apply the same crop to each page.</div>
        <div className="di-fields">
          <label>Crop · left, top, right, bottom<Input placeholder="0, 0, 100, 100" value={crop}
            onChange={(e) => setCrop(e.target.value)} /></label>
          <label>Column dividers from left<Input placeholder="25, 55, 75" value={columns}
            onChange={(e) => setColumns(e.target.value)} /></label>
        </div>
      </>}
      <div className="di-fields">
        <label>Header row per table<InputNumber min={1} max={10000} precision={0} placeholder="Automatic"
          value={form.header_row ?? null} onChange={(n) => patch({ header_row: n ?? undefined })} /></label>
        <label>Date order<Select value={form.date_order ?? "iso"} onChange={(v: string) => patch({ date_order: v })}
          options={["iso", "dmy", "mdy", "ymd"].map((v, i) => ({ value: v, label:
            ["ISO dates only", "Day / month / year", "Month / day / year", "Year / month / day"][i] }))} /></label>
        <label>Default currency<Input maxLength={3} value={form.currency ?? ""} placeholder="CAD"
          onChange={(e) => patch({ currency: e.target.value.toUpperCase() || undefined })} /></label>
      </div>
      <strong>Source column numbers</strong>
      <div>Leave all blank for automatic detection. To override, choose a date and a single amount or debit and credit columns.</div>
      <div className="di-fields">{(Object.keys(fields) as Field[]).map((field) => {
        const index = form.mapping?.[field];
        return <label key={field}>{fields[field]}<InputNumber value={index === undefined ? null : index + 1}
          min={1} max={256} precision={0} placeholder="Column" onChange={(n) => {
            const mapping = { ...form.mapping };
            if (n == null) delete mapping[field];
            else mapping[field] = n - 1;
            patch({ mapping });
          }} />{index !== undefined && selectedHeader?.cells[index]}</label>;
      })}</div>
      <strong>Check one account against the statement</strong>
      <div className="di-fields">
        <label>Account convention<Select allowClear placeholder="Optional" value={form.convention}
          options={[{ label: "Credits increase balance", value: "credit_increases" },
            { label: "Debits increase balance", value: "debit_increases" }]}
          onChange={(v: string | undefined) => patch({ convention: v })} /></label>
        {(["opening", "closing"] as const).map((k) => <label key={k}>{k === "opening" ? "Opening" : "Closing"} balance
          <Input value={form[k] ?? ""} placeholder="0.00" onChange={(e) => patch({ [k]: e.target.value || undefined })} />
        </label>)}
      </div>
      <strong>Compare statement periods</strong>
      <div>Enter the account and both dates to find gaps between statements in this case with the same account and currency.</div>
      <div className="di-fields">
        <label>Account reference<Input value={form.account_ref ?? ""} maxLength={120}
          onChange={(e) => patch({ account_ref: e.target.value || undefined })} /></label>
        {(["period_start", "period_end"] as const).map((k) => <label key={k}>{k === "period_start" ? "From" : "Through"}
          <Input type="date" value={form[k] ?? ""} onChange={(e) => patch({ [k]: e.target.value || undefined })} />
        </label>)}
      </div>
      {run.error && <Alert type="error" title={run.error.message} />}
    </div>}
  </Modal>;
}
