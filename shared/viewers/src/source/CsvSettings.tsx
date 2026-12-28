import { api, ApiError } from "@caseorg/api-client/api";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Modal, Select } from "antd";
import { useState } from "react";
import type { CsvOptions, ReaderModel } from "./types";

interface Props {
  code: string;
  model: ReaderModel;
}

interface CsvPreview extends CsvOptions {
  rows: string[][];
  line_ranges: [number, number][];
  record_numbers?: number[];
  ambiguous_date_columns?: number[][];
  truncated: boolean;
  preview: string;
}

const delimiters: Record<CsvOptions["delimiter"], string> = {
  auto: "Detect automatically", ",": "Comma", ";": "Semicolon", "\t": "Tab", "|": "Pipe",
};
const encodings: Record<CsvOptions["encoding"], string> = {
  auto: "Detect automatically", "utf-8": "UTF-8", "utf-16": "UTF-16 with BOM",
  cp949: "Korean (CP949)", cp1252: "Western (Windows-1252)",
};
const delimiterOptions = Object.entries(delimiters).map(([value, label]) => ({ value, label }));
const encodingOptions = Object.entries(encodings).map(([value, label]) => ({ value, label }));
const quotes = { double: "Double quotes", single: "Single quotes", none: "No quoting" };
const quoteOptions = Object.entries(quotes).map(([value, label]) => ({ value, label }));

export function CsvSettings({ code, model }: Props) {
  const [open, setOpen] = useState(false);
  const busy = model.latest_run?.status === "pending" || model.latest_run?.status === "running";
  return (
    <>
      <Button size="small" disabled={busy} onClick={() => setOpen(true)}>CSV settings</Button>
      {open && !busy && <CsvDialog code={code} model={model} close={() => setOpen(false)} />}
    </>
  );
}

function CsvDialog({ code, model, close }: Props & { close: () => void }) {
  const { label, version } = model;
  const [options, setOptions] = useState<CsvOptions>(model.run?.details.csv_options ?? {
    encoding: "auto", delimiter: "auto",
  });
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const url = `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/csv`;
  const readerKey = ["reader", code, label, version];
  const preview = useMutation({
    gcTime: 0,
    mutationFn: () => api<CsvPreview>(url, { method: "POST", body: JSON.stringify({ options }) }),
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) qc.invalidateQueries({ queryKey: readerKey });
    },
  });
  const apply = useMutation({
    gcTime: 0,
    mutationFn: (token: string) => api<{ generation: number }>(url, {
      method: "POST", body: JSON.stringify({ options, preview: token }),
    }),
    onSuccess: () => {
      close();
      message.info("New CSV reading queued. The reader will update when it finishes.");
      qc.invalidateQueries({ queryKey: readerKey });
      qc.invalidateQueries({ queryKey: ["evidence", code, label] });
    },
    onError: () => {
      preview.reset();
      qc.invalidateQueries({ queryKey: readerKey });
    },
  });
  const busy = preview.isPending || apply.isPending;
  const sample = preview.data;
  const error = preview.error ?? apply.error;
  function change(next: CsvOptions) {
    setOptions(next);
    preview.reset();
    apply.reset();
  }

  return (
    <Modal
      open title="CSV settings" width={740} onCancel={() => { if (!apply.isPending) close(); }}
      okText="Apply settings" onOk={() => { if (sample?.rows.length && !busy) apply.mutate(sample.preview); }}
      okButtonProps={{ loading: apply.isPending, disabled: !sample?.rows.length || busy }}
      cancelButtonProps={{ disabled: apply.isPending }}
    >
      <div className="src-csv-settings">
        <p>Preview the columns before starting a new reading. The original file and earlier citations stay unchanged.</p>
        <div className="src-csv-settings__controls">
          <label>Encoding
            <Select aria-label="Encoding" options={encodingOptions} value={options.encoding} disabled={busy}
              onChange={(encoding: CsvOptions["encoding"]) => change({ ...options, encoding })} />
          </label>
          <label>Delimiter
            <Select aria-label="Delimiter" options={delimiterOptions} value={options.delimiter} disabled={busy}
              onChange={(delimiter: CsvOptions["delimiter"]) => change({ ...options, delimiter })} />
          </label>
          <label>Quoting
            <Select aria-label="Quoting" options={quoteOptions} value={options.quoting ?? "double"} disabled={busy}
              onChange={(quoting: keyof typeof quotes) => change({ ...options, quoting })} />
          </label>
          <Button aria-label="Preview" aria-busy={preview.isPending}
            disabled={busy} loading={preview.isPending} onClick={() => { apply.reset(); preview.mutate(); }}>
            Preview
          </Button>
        </div>
        {error && <Alert type="error" showIcon title={error.message} />}
        {sample && (
          <>
            <div role="status">
              {encodings[sample.encoding]} · {delimiters[sample.delimiter]} · {quotes[options.quoting ?? "double"]} · {" "}
              {sample.truncated ? "First 10 non-empty rows" : sample.rows.length ? "All non-empty rows" : "No non-empty rows"}
            </div>
            {sample.ambiguous_date_columns?.some((columns) => columns.length > 0) && (
              <Alert type="warning" showIcon title="Check the date order"
                description="Highlighted dates could be day first or month first. The reader keeps the original text." />
            )}
            {sample.rows.length > 0 && (
              <div className="src-csv-settings__preview" tabIndex={0}>
                <table className="src-grid" aria-label="CSV preview">
                  <tbody>{sample.rows.map((row, index) => {
                    const [start, end] = sample.line_ranges[index];
                    return (
                      <tr key={start}>
                        <th scope="row">
                          {sample.record_numbers && <>Record {sample.record_numbers[index]}<br /></>}
                          {start === end ? `Line ${start}` : `Lines ${start}–${end}`}
                        </th>
                        {row.map((text, col) => (
                          <td key={col}>
                            {sample.ambiguous_date_columns?.[index]?.includes(col + 1)
                              ? <mark title="Check day and month order">{text}</mark> : text}
                          </td>
                        ))}
                      </tr>
                    );
                  })}</tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
