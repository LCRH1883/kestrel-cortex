import { useEffect, useState } from "react";
import { Button, Input } from "antd";
import { formatDateTime, zoneParts } from "@caseorg/ui/time/zoneTime";
import { wallInput } from "./noteWords";

/** The note's date and time as quiet text; choosing it opens a field, for a call or meeting that was earlier. */
export function NoteDate({ value, chosen, readOnly, onChange }: {
  value: string;
  /** The date was set by the writer, so it can be put back to when the note was written. */
  chosen: boolean;
  readOnly?: boolean;
  /** The new wall-clock time ("2026-03-03T09:30") in the app's time zone, or null for when the note was written. */
  onChange: (next: string | null) => void;
}) {
  // A date chosen for a note not saved yet is already wall-clock time; a saved one is an instant.
  const wall = /T\d\d:\d\d$/.test(value);
  const saved = wall ? value : wallInput(zoneParts(value));
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(saved);
  useEffect(() => setText(saved), [saved]);
  const shown = wall ? value.replace("T", " ") : formatDateTime(value);
  if (readOnly) return <span className="note-date num">{shown}</span>;
  if (!editing) {
    return (
      <button type="button" className="note-date num" title="Change the date and time" aria-label={`Date and time: ${shown}. Change it`}
        onClick={() => setEditing(true)}>{shown}</button>
    );
  }
  // A half-typed or emptied date reads as empty: that keeps the date there was, never removes it.
  const commit = () => { setEditing(false); if (text && text !== saved) onChange(text); else setText(saved); };
  return (
    <span className="note-date-edit" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) commit(); }}
      onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setText(saved); setEditing(false); } }}>
      <Input type="datetime-local" size="small" autoFocus className="note-date-field num" aria-label="Date and time of the note"
        value={text} onChange={(e) => setText(e.target.value)} onPressEnter={commit} />
      {chosen && (
        <Button size="small" type="text" title="Use the time the note was written" onMouseDown={(e) => e.preventDefault()}
          onClick={() => { setEditing(false); onChange(null); }}>Reset</Button>
      )}
    </span>
  );
}
