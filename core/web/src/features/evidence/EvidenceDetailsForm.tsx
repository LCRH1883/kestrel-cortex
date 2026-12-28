import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input } from "antd";
import { useState, type ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { EditProp } from "@caseorg/ui/shell/itemParts";
import { AiBox, PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { DateInputs, EditDate, EditText, type DateDraft } from "./EditField";
import { documentDate, type DetailValues } from "./filesTable";
import "./files.css";

/** GET/PATCH proceedings/<code>/evidence/<label>/details (documents.api_details). */
export interface ItemDetails {
  label: string;
  stored: DetailValues;
  details: DetailValues;
  derived_from: "email" | "letter" | "fax" | "chat" | null;
  locked: (keyof DetailValues)[];
  suggestion: {
    fingerprint: string; source: string; version: number;
    values: Partial<Pick<DetailValues, "author" | "document_date" | "date_precision">>;
  } | null;
  placeholder: boolean;
  events: number;
  exhibit?: string;
}

const TEXT: { key: keyof DetailValues; label: string; empty: string; max: number; long?: boolean; hint?: string }[] = [
  { key: "document_type", label: "Type", empty: "Add a type", max: 80 },
  { key: "author", label: "Author", empty: "Add an author", max: 300 },
  { key: "recipients", label: "Recipients", empty: "Add recipients", max: 2000, hint: "Names, separated by ;" },
  { key: "custodian", label: "Kept by", empty: "Add who kept it", max: 200 },
  { key: "document_number", label: "Document number", empty: "Add a number", max: 80 },
  { key: "source_folder", label: "Folder", empty: "Not in a folder", max: 1000 },
  { key: "memo", label: "Memo", empty: "Add a memo", max: 5000, long: true },
];

export const detailsKey = (code: string, label: string) => ["evidence", code, label, "details"] as const;
const url = (code: string, label: string) => `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/details`;

function asText(values: DetailValues, key: keyof DetailValues): string {
  const value = values[key];
  return Array.isArray(value) ? value.join("; ") : (value ?? "");
}

type Save = (body: Record<string, unknown>, done?: () => void) => void;

/** The item's details as rows edited where they stand; each row saves by itself. Saving never changes the file. */
export function EvidenceDetailsForm({ code, label, more }: {
  code: string; label: string;
  /** Rows kept elsewhere that belong in the same list, e.g. tags. */
  more?: ReactNode;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const query = useQuery({ queryKey: detailsKey(code, label), queryFn: ({ signal }) => api<ItemDetails>(url(code, label), { signal }) });
  const change = useMutation({
    mutationFn: (body: Record<string, unknown>) => api<ItemDetails>(url(code, label), { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: (data) => {
      qc.setQueryData(detailsKey(code, label), data);
      message.success("Details saved. The file itself is unchanged.");
      void qc.invalidateQueries({ queryKey: ["evidence", code], exact: true });
    },
    onError: (e: Error) => message.error(e.message),
  });
  const save: Save = (body, done) => change.mutate(body, { onSuccess: () => done?.() });

  const d = query.data;
  if (query.isError) {
    return <Alert type="warning" showIcon title="Details could not be loaded."
      action={<Button size="small" onClick={() => query.refetch()}>Retry</Button>} />;
  }
  if (!d) return null;
  const locked = new Set(d.locked);
  const from = (key: keyof DetailValues) => (locked.has(key) ? `From the ${d.derived_from}` : undefined);
  const date: DateDraft = { document_date: asText(d.details, "document_date"), date_precision: asText(d.details, "date_precision") };

  return (
    <>
      {d.suggestion && <Suggestion key={d.suggestion.fingerprint} code={code} label={label} suggestion={d.suggestion}
        saving={change.isPending} save={save} />}
      <PanelSection title="Document details">
        {d.placeholder && <p className="files-note" role="status">Physical item, no file. Describe it here.</p>}
        <PropertyList>
          <EditProp label="Document date" empty="Add a date" readOnly={locked.has("document_date")} note={from("document_date")}
            value={documentDate(date.document_date, d.details.date_precision)}
            edit={(done) => <EditDate name="Document date" value={date} saving={change.isPending} done={done}
              onSave={(next, saved) => save({
                ...(next.document_date !== date.document_date ? { document_date: next.document_date } : {}),
                ...(next.date_precision !== date.date_precision ? { date_precision: next.date_precision || "day" } : {}),
              }, saved)} />} />
          {TEXT.map((f) => {
            const text = asText(d.details, f.key);
            return (
              <EditProp key={f.key} label={f.label} empty={f.empty} readOnly={locked.has(f.key)} note={from(f.key)} value={text}
                edit={(done) => <EditText name={f.label} value={text} max={f.max} long={f.long} placeholder={f.hint}
                  saving={change.isPending} done={done}
                  onSave={(next, saved) => save({
                    [f.key]: f.key === "recipients" ? next.split(/[;\n]/).map((x) => x.trim()).filter(Boolean) : next,
                  }, saved)} />} />
            );
          })}
          {more}
          {d.exhibit && <Prop label="Exhibit">{d.exhibit}</Prop>}
        </PropertyList>
      </PanelSection>
    </>
  );
}

/** What the file's own properties say, waiting for Accept, Edit or Dismiss. */
function Suggestion({ code, label, suggestion: s, saving, save }: {
  code: string; label: string; suggestion: NonNullable<ItemDetails["suggestion"]>; saving: boolean; save: Save;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [editing, setEditing] = useState(false);
  const [date, setDate] = useState<DateDraft>({ document_date: s.values.document_date ?? "", date_precision: s.values.date_precision ?? "day" });
  const [author, setAuthor] = useState(s.values.author ?? "");
  const dismiss = useMutation({
    mutationFn: () => api<ItemDetails>(`${url(code, label)}/dismiss`, { method: "POST", body: JSON.stringify({ fingerprint: s.fingerprint }) }),
    onSuccess: (data) => qc.setQueryData(detailsKey(code, label), data),
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <div className="files-suggest">
      <AiBox title={`Suggested from the file’s properties (version ${s.version})`} note="Nothing is filled in until you accept."
        actions={editing ? <>
          <Button size="small" type="primary" loading={saving} onClick={() => save({
            ...(s.values.document_date ? date : {}), ...(s.values.author ? { author } : {}),
          })}>Save</Button>
          <Button size="small" type="text" disabled={saving} onClick={() => setEditing(false)}>Cancel</Button>
        </> : <>
          <Button size="small" type="primary" loading={saving} onClick={() => save(s.values)}>Accept</Button>
          <Button size="small" onClick={() => setEditing(true)}>Edit</Button>
          <Button size="small" type="text" loading={dismiss.isPending} onClick={() => dismiss.mutate()}>Dismiss</Button>
        </>}>
        {editing ? <div className="edit-field">
          {s.values.document_date && <DateInputs autoFocus name="Suggested document date" value={date} onChange={setDate} />}
          {s.values.author && <Input size="small" aria-label="Suggested author" maxLength={300} value={author}
            onChange={(e) => setAuthor(e.target.value)} />}
        </div> : <>
          {s.values.document_date && <div>Document date: <b>{documentDate(s.values.document_date, s.values.date_precision)}</b></div>}
          {s.values.author && <div>Author: <b>{s.values.author}</b></div>}
        </>}
      </AiBox>
    </div>
  );
}
