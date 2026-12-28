import { Button, Input, Select } from "antd";
import { useState } from "react";
import type { DatePrecision } from "./filesTable";
import "./files.css";

const PRECISIONS: { value: DatePrecision; label: string }[] = [
  { value: "day", label: "Day" }, { value: "month", label: "Month" }, { value: "year", label: "Year" },
];

function Buttons({ saving, disabled, onSave, onCancel }: {
  saving?: boolean; disabled?: boolean; onSave: () => void; onCancel: () => void;
}) {
  return (
    <span className="edit-field-actions">
      <Button size="small" type="primary" loading={saving} disabled={disabled} onClick={onSave}>Save</Button>
      <Button size="small" type="text" disabled={saving} onClick={onCancel}>Cancel</Button>
    </span>
  );
}

/** The editor of one text row (EditProp). Enter saves, or ⌘/Ctrl+Enter in a long text; Escape gives up. */
export function EditText({ name, value, long, max, placeholder, saving, onSave, done }: {
  name: string; value: string; long?: boolean; max?: number; placeholder?: string; saving?: boolean;
  /** Called only when the text changed; call `done` when it is saved. */
  onSave: (value: string, done: () => void) => void;
  done: () => void;
}) {
  const [draft, setDraft] = useState(value);
  const save = () => {
    if (saving) return;
    if (draft === value) done();
    else onSave(draft, done);
  };
  return (
    <div className="edit-field">
      {long ? (
        <Input.TextArea autoFocus aria-label={name} autoSize={{ minRows: 2, maxRows: 6 }} maxLength={max} value={draft}
          placeholder={placeholder} onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); } }} />
      ) : (
        <Input autoFocus size="small" aria-label={name} maxLength={max} value={draft} placeholder={placeholder}
          onChange={(e) => setDraft(e.target.value)} onPressEnter={(e) => { if (!e.nativeEvent.isComposing) save(); }} />
      )}
      <Buttons saving={saving} onSave={save} onCancel={done} />
    </div>
  );
}

export type DateDraft = { document_date: string; date_precision: string };

export function DateInputs({ name, value, onChange, autoFocus }: {
  name: string; value: DateDraft; onChange: (value: DateDraft) => void; autoFocus?: boolean;
}) {
  return (
    <span className="files-date">
      <Input autoFocus={autoFocus} size="small" type="date" aria-label={name} value={value.document_date}
        onChange={(e) => onChange({ ...value, document_date: e.target.value })} />
      <Select size="small" aria-label="Date precision" value={value.date_precision || "day"} options={PRECISIONS}
        onChange={(date_precision: string) => onChange({ ...value, date_precision })} />
    </span>
  );
}

/** The editor of a date and how exact it is. */
export function EditDate({ name, value, saving, onSave, done }: {
  name: string; value: DateDraft; saving?: boolean;
  onSave: (value: DateDraft, done: () => void) => void;
  done: () => void;
}) {
  const [draft, setDraft] = useState(value);
  const same = draft.document_date === value.document_date && (draft.date_precision || "day") === (value.date_precision || "day");
  return (
    <div className="edit-field">
      <DateInputs autoFocus name={name} value={draft} onChange={setDraft} />
      <Buttons saving={saving} onSave={() => (same ? done() : onSave(draft, done))} onCancel={done} />
    </div>
  );
}
