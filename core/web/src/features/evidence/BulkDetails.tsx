import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Modal, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { bulkChanges, bulkText, undoRequest, type BulkOutcome, type DetailValues } from "./filesTable";

const FIELDS: { key: keyof DetailValues; label: string; max: number; hint?: string }[] = [
  { key: "document_type", label: "Type", max: 80 },
  { key: "author", label: "Author", max: 300 },
  { key: "recipients", label: "Recipients", max: 2000, hint: "Names, separated by ;" },
  { key: "custodian", label: "Kept by", max: 200 },
  { key: "document_number", label: "Document number", max: 80 },
];

const url = (code: string) => `proceedings/${encodeURIComponent(code)}/evidence-details`;

/** The "Edit details…" dialog for every ticked row: preview what changes, apply, then Undo in the bar. Only filled
 * fields change; emails and chats keep the date, author and people their message gives. Files never change. */
export function BulkDetails({ code, labels, disabled, open, setOpen }: {
  code: string; labels: string[]; disabled?: boolean; open: boolean; setOpen: (open: boolean) => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form, setForm] = useState<Partial<Record<keyof DetailValues, string>>>({});
  const [preview, setPreview] = useState<BulkOutcome>();
  const [last, setLast] = useState<{ text: string; undo?: ReturnType<typeof undoRequest> }>();
  const selection = labels.join("\n");
  const shown = useRef(selection);
  useEffect(() => {
    shown.current = selection;
    setLast(undefined);
  }, [selection]);
  const changes = bulkChanges(form);
  const send = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<BulkOutcome>(url(code), { method: "POST", body: JSON.stringify(body) }),
    onError: (e: Error) => message.error(e.message),
    onSettled: (_data, _error, body) => {
      if (!body.preview) void qc.invalidateQueries({ queryKey: ["evidence", code] });
    },
  });
  const busy = disabled || send.isPending;
  const set = (key: keyof DetailValues) => (value: string) => {
    setPreview(undefined);
    setForm((old) => ({ ...old, [key]: value }));
  };

  function close() {
    if (send.isPending) return;
    setOpen(false);
    setForm({});
    setPreview(undefined);
  }

  function apply() {
    const asked = selection;
    send.mutate({ labels, changes }, {
      onSuccess: (result) => {
        const text = bulkText(result);
        if (asked !== shown.current) message.info(text);
        else setLast({ text, undo: undoRequest(result) });
        close();
        setOpen(false);
      },
    });
  }

  function undo() {
    if (!last?.undo) return;
    send.mutate(last.undo, { onSuccess: () => setLast({ text: "Undone. Each item has its earlier details back." }) });
  }

  return (
    <>
      <span className="ev-bulk-last" role="status">
        {last?.text}
        {last?.undo && <Button size="small" type="link" disabled={busy} onClick={undo}>Undo</Button>}
      </span>
      <Modal open={open} title={`Edit details of ${labels.length} ${labels.length === 1 ? "item" : "items"}`} destroyOnHidden
        onCancel={close}
        footer={[
          <Button key="cancel" disabled={send.isPending} onClick={close}>Cancel</Button>,
          <Button key="preview" disabled={!Object.keys(changes).length || send.isPending}
            onClick={() => send.mutate({ labels, changes, preview: true }, { onSuccess: setPreview })}>Preview</Button>,
          <Button key="apply" type="primary" disabled={!preview?.changed.length || send.isPending} loading={send.isPending}
            onClick={apply}>Apply to {preview?.changed.length ?? 0}</Button>,
        ]}>
        <div className="form-rows">
          <label className="field-label" htmlFor="bulk-dd-date">Document date</label>
          <span className="files-date">
            <Input id="bulk-dd-date" size="small" type="date" value={form.document_date ?? ""}
              onChange={(e) => set("document_date")(e.target.value)} />
            <Select size="small" aria-label="Date precision" value={form.date_precision || "day"}
              options={[{ value: "day", label: "Day" }, { value: "month", label: "Month" }, { value: "year", label: "Year" }]}
              onChange={set("date_precision")} />
          </span>
          {FIELDS.map((f) => (
            <div key={f.key} className="files-field">
              <label className="field-label" htmlFor={`bulk-dd-${f.key}`}>{f.label}</label>
              <Input id={`bulk-dd-${f.key}`} size="small" maxLength={f.max} placeholder={f.hint}
                value={form[f.key] ?? ""} onChange={(e) => set(f.key)(e.target.value)} />
            </div>
          ))}
          <p className="note">Empty fields are left as they are. The files themselves never change.</p>
          {preview && <p role="status" className="files-preview">{bulkText(preview)}</p>}
        </div>
      </Modal>
    </>
  );
}
