import { Button, Input, Select } from "antd";
import { useState, type ReactNode } from "react";
import { EditProp } from "@caseorg/ui/shell/itemParts";
import "./itemTable.css";

/** Put the row back to text without taking the cursor from the field someone has just moved to. */
export function closeKeepingFocus(done: () => void, next?: EventTarget | null) {
  const at = next instanceof HTMLElement ? next : document.activeElement;
  done();
  if (at instanceof HTMLElement && at !== document.body) {
    requestAnimationFrame(() => { if (at.isConnected) at.focus(); });
  }
}

/** A text detail edited in place: it saves on Enter or when you leave it, and stays open if saving fails. */
export function TextProp({ label, name, value, empty, area, required, maxLength, placeholder, readOnly, note, show, date, onSave }: {
  label: string;
  /** Accessible name of the field when it differs from the label. */
  name?: string;
  value: string;
  empty: string;
  area?: boolean;
  required?: boolean;
  maxLength?: number;
  placeholder?: string;
  readOnly?: boolean;
  note?: ReactNode;
  /** How the value reads, when not as typed (a date). */
  show?: ReactNode;
  date?: boolean;
  onSave: (next: string) => Promise<unknown>;
}) {
  return (
    <EditProp label={label} name={name} empty={empty} readOnly={readOnly} note={note} value={value ? show ?? value : ""}
      edit={(done) => (
        <TextEditor name={name ?? label} value={value} area={area} required={required} maxLength={maxLength} date={date}
          placeholder={placeholder} onSave={onSave} onDone={done} />
      )} />
  );
}

function TextEditor({ name, value, area, required, maxLength, placeholder, date, onSave, onDone }: {
  name: string;
  value: string;
  area?: boolean;
  required?: boolean;
  maxLength?: number;
  placeholder?: string;
  date?: boolean;
  onSave: (next: string) => Promise<unknown>;
  onDone: () => void;
}) {
  const [text, setText] = useState(value);
  const [busy, setBusy] = useState(false);
  const commit = async (next: EventTarget | null) => {
    if (busy) return;
    const wanted = text.trim();
    if (wanted === value.trim() || (required && !wanted)) return closeKeepingFocus(onDone, next);
    setBusy(true);
    try {
      await onSave(wanted);
      closeKeepingFocus(onDone);
    } catch {
      setBusy(false); // The screen says what went wrong; the words stay here.
    }
  };
  if (area) {
    return <Input.TextArea autoFocus aria-label={name} value={text} readOnly={busy} maxLength={maxLength} placeholder={placeholder}
      autoSize={{ minRows: 2, maxRows: 12 }} onChange={(e) => setText(e.target.value)} onBlur={(e) => commit(e.relatedTarget)} />;
  }
  if (date) {
    return <input type="date" className="edit-date" autoFocus aria-label={name} value={text} readOnly={busy}
      onChange={(e) => setText(e.target.value)} onBlur={(e) => commit(e.relatedTarget)}
      onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />;
  }
  return <Input autoFocus aria-label={name} value={text} readOnly={busy} maxLength={maxLength} placeholder={placeholder}
    onChange={(e) => setText(e.target.value)} onBlur={(e) => commit(e.relatedTarget)}
    onPressEnter={(e) => e.currentTarget.blur()} />;
}

/** A choice edited in place: picking one saves it. */
export function PickProp<T extends string>({ label, name, value, shown, empty = "Choose", options, readOnly, note, onSave }: {
  label: string;
  name?: string;
  value: T;
  /** How the value reads, e.g. with a mark. */
  shown?: ReactNode;
  empty?: string;
  options: readonly { value: T; label: string }[];
  readOnly?: boolean;
  note?: ReactNode;
  onSave: (next: T) => unknown;
}) {
  return (
    <EditProp label={label} name={name} empty={empty} readOnly={readOnly} note={note}
      value={shown ?? options.find((o) => o.value === value)?.label}
      edit={(done) => (
        <Select<T> aria-label={name ?? label} className="edit-wide" autoFocus defaultOpen value={value} options={[...options]}
          onBlur={(e) => closeKeepingFocus(done, e.relatedTarget)}
          onChange={(next) => { if (next !== value) void onSave(next); done(); }} />
      )} />
  );
}

/** A detail that needs more than one click to change (a list of people, a firm): it has its own Save and Cancel. */
export function BoxProp<V>({ label, name, value, empty, initial, readOnly, note, edit, onSave }: {
  label: string;
  name?: string;
  value?: ReactNode;
  empty: string;
  initial: V;
  readOnly?: boolean;
  note?: ReactNode;
  edit: (draft: V, set: (next: V) => void) => ReactNode;
  onSave: (next: V) => Promise<unknown>;
}) {
  return (
    <EditProp label={label} name={name} empty={empty} readOnly={readOnly} note={note} value={value}
      edit={(done) => <BoxEditor initial={initial} edit={edit} onSave={onSave} onDone={done} />} />
  );
}

function BoxEditor<V>({ initial, edit, onSave, onDone }: {
  initial: V;
  edit: (draft: V, set: (next: V) => void) => ReactNode;
  onSave: (next: V) => Promise<unknown>;
  onDone: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      await onSave(draft);
      onDone();
    } catch {
      setBusy(false); // The screen says what went wrong.
    }
  };
  return (
    <div className="edit-box">
      {edit(draft, setDraft)}
      <div>
        <Button size="small" type="primary" loading={busy} onClick={save}>Save</Button>
        <Button size="small" onClick={onDone}>Cancel</Button>
      </div>
    </div>
  );
}
