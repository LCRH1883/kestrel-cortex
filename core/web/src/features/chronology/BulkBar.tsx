import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, AutoComplete, Button, Modal, Radio, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import { eventCount, gridApi, outcomeText, type BulkOp, type BulkResult, type BulkStep, type MergeResult } from "./gridApi";
import { dateText } from "./eventDates";
import type { ChronEvent, PartyChoice } from "./types";

type Edit = "issues" | "tags" | "people" | "archive" | "restore";

/** The last change, kept by the page so its Undo stays after the changed rows leave the list. */
export interface LastChange {
  text: string;
  undo?: () => Promise<unknown>;
}

const ROLES = [
  { value: "actor", label: "Actor" },
  { value: "recipient", label: "Recipient" },
  { value: "author", label: "Author" },
  { value: "witness", label: "Witness" },
  { value: "mentioned", label: "Mentioned" },
];

/** The bar under the grid while rows are ticked: Edit issues, Edit tags, Edit people, Copy, Merge, Archive.
 * Every change previews first; the outcome stays here with an Undo until other rows are ticked. */
export function BulkBar({ code, ids, rows, claims, people, tags, archivedView, onClear, last, setLast }: {
  code: string;
  /** Ticked rows in the order they were ticked: the first is the base of a merge. */
  ids: number[];
  rows: ChronEvent[];
  claims: { value: string; label: string }[];
  people: PartyChoice[];
  tags: string[];
  archivedView: boolean;
  onClear: () => void;
  last: LastChange | undefined;
  setLast: (last: LastChange | undefined) => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [edit, setEdit] = useState<Edit | null>(null);
  const [merging, setMerging] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: ["chronology", code] });
  // The dialogs unmount when they close, so focus is put back here by hand: on the button that opened the dialog,
  // or after a change on Undo (the ticked rows may have gone), else on Close.
  const bar = useRef<HTMLDivElement>(null);
  const refocus = (action: string) => window.setTimeout(() => {
    const find = (a: string) => bar.current?.querySelector<HTMLElement>(`[data-action="${a}"]:not([disabled])`);
    (find(action) ?? find("undo") ?? find("close"))?.focus();
  }, 50);

  const undo = useMutation({
    mutationFn: (run: () => Promise<unknown>) => run(),
    onSuccess: () => {
      setLast({ text: "Undone." });
      refocus("close");
    },
    onError: (e: Error) => message.error(e.message),
    onSettled: refresh,
  });
  const copy = useMutation({
    mutationFn: async () => {
      const made: number[] = [];
      for (const id of ids) made.push((await gridApi.copy(code, id)).id);
      return made;
    },
    onSuccess: (made) => setLast({
      text: `Copied ${eventCount(made.length)}. The copies belong to this case only.`,
      undo: async () => { for (const id of made) await gridApi.remove(code, id); },
    }),
    onError: (e: Error) => message.error(e.message),
    onSettled: refresh,
  });

  const busy = undo.isPending || copy.isPending;
  const n = ids.length;
  return (
    <div ref={bar} className="bulk-bar" role="group" aria-label="Change the ticked events">
      {n > 0 && (
        <>
          <strong>{eventCount(n)} ticked</strong>
          <Button size="small" data-action="issues" disabled={busy} onClick={() => setEdit("issues")}>Edit issues</Button>
          <Button size="small" data-action="tags" disabled={busy} onClick={() => setEdit("tags")}>Edit tags</Button>
          <Button size="small" data-action="people" disabled={busy} onClick={() => setEdit("people")}>Edit people</Button>
          <Button size="small" disabled={busy} loading={copy.isPending} onClick={() => copy.mutate()}>Copy</Button>
          <Button size="small" data-action="merge" disabled={busy || n < 2} title={n < 2 ? "Tick at least two events to merge" : undefined}
            onClick={() => setMerging(true)}>Merge…</Button>
          {archivedView
            ? <Button size="small" data-action="restore" disabled={busy} onClick={() => setEdit("restore")}>Restore</Button>
            : <Button size="small" data-action="archive" disabled={busy} onClick={() => setEdit("archive")}>Archive</Button>}
        </>
      )}
      <span className="chr-bulk-last" role="status">
        {last?.text}
        {last?.undo && (
          <Button size="small" type="link" data-action="undo" disabled={busy} onClick={() => undo.mutate(last.undo!)}>
            Undo
          </Button>
        )}
      </span>
      <Button size="small" type="link" className="chr-bulk-close" data-action="close" onClick={() => { onClear(); setLast(undefined); }}>{n > 0 ? "Clear" : "Close"}</Button>
      {edit && (
        <ChangeModal code={code} ids={ids} edit={edit} claims={claims} people={people} tags={tags}
          onClose={() => { refocus(edit); setEdit(null); }}
          onDone={(result, verb) => {
            setEdit(null);
            refocus("undo");
            void refresh();
            setLast({
              text: outcomeText(result, verb),
              undo: result.undo.length ? () => gridApi.undo(code, result.undo) : undefined,
            });
          }} />
      )}
      {merging && (
        <MergeModal code={code} ids={ids} rows={rows} onClose={() => { refocus("merge"); setMerging(false); }}
          onDone={(result) => {
            setMerging(false);
            refocus("undo");
            void refresh();
            onClear();
            message.success(`Merged ${eventCount(result.merging.length + 1)}. The others are archived and point to the first.`);
            const base = rows.find((e) => e.id === result.base);
            setLast({
              text: base ? `Merged into “${dateText(base.date_label)} · ${base.description}”.` : "Merged.",
              undo: result.undo ? () => gridApi.undoMerge(code, result.undo!) : undefined,
            });
          }} />
      )}
    </div>
  );
}

function ChangeModal({ code, ids, edit, claims, people, tags, onClose, onDone }: {
  code: string; ids: number[]; edit: Edit;
  claims: { value: string; label: string }[]; people: PartyChoice[]; tags: string[];
  onClose: () => void; onDone: (r: BulkResult, verb: string) => void;
}) {
  const { message } = App.useApp();
  const [mode, setMode] = useState<"add" | "remove">("add");
  const [value, setValue] = useState<string>("");
  const [role, setRole] = useState<string>("actor");
  const [preview, setPreview] = useState<BulkResult>();
  const step = (): BulkStep | null => {
    if (edit === "archive" || edit === "restore") return { op: edit, ids };
    if (!value.trim()) return null;
    const op = `${mode}_${edit === "issues" ? "issue" : edit === "tags" ? "tag" : "person"}` as BulkOp;
    if (edit === "issues") return { op, ids, issue: value };
    if (edit === "tags") return { op, ids, tag: value.trim() };
    return { op, ids, person: Number(value), role: mode === "add" ? role : null };
  };
  const verbs: Record<Edit, string> = {
    issues: mode === "add" ? "add the issue to" : "remove the issue from",
    tags: mode === "add" ? "add the tag to" : "remove the tag from",
    people: mode === "add" ? "add the person to" : "remove the person from",
    archive: "archive", restore: "restore",
  };
  const check = useMutation({
    mutationFn: (s: BulkStep) => gridApi.bulk(code, s, true),
    onSuccess: setPreview,
    onError: (e: Error) => message.error(e.message),
  });
  const apply = useMutation({
    mutationFn: (s: BulkStep) => gridApi.bulk(code, s),
    onSuccess: (r) => onDone(r, verbs[edit]),
    onError: (e: Error) => message.error(e.message),
  });
  // Archive and restore preview at once: there is nothing to choose.
  useEffect(() => {
    if (edit === "archive" || edit === "restore") check.mutate({ op: edit, ids });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const current = step();
  const titles: Record<Edit, string> = {
    issues: "Edit issues", tags: "Edit tags", people: "Edit people", archive: "Archive events", restore: "Restore events",
  };
  return (
    <Modal open title={`${titles[edit]} · ${eventCount(ids.length)}`} destroyOnHidden onCancel={onClose}
      okText={edit === "archive" ? "Archive" : edit === "restore" ? "Restore" : "Apply"}
      okButtonProps={{ disabled: !current || !preview || !preview.changed.length, loading: apply.isPending }}
      onOk={() => current && apply.mutate(current)}>
      <div className="form-rows chr-bulk-form">
        {(edit === "issues" || edit === "tags" || edit === "people") && (
          <>
            <Radio.Group aria-label="Add or remove" value={mode} onChange={(e) => { setMode(e.target.value as "add" | "remove"); setPreview(undefined); }}
              options={[{ value: "add", label: "Add" }, { value: "remove", label: "Remove" }]} />
            <label className="field-label" htmlFor="chr-bulk-value">
              {edit === "issues" ? "Issue" : edit === "tags" ? "Tag" : "Person"}
            </label>
            {edit === "tags" ? (
              <AutoComplete id="chr-bulk-value" value={value} maxLength={60} placeholder="Choose or type a tag"
                onChange={(v) => { setValue(v); setPreview(undefined); }}
                options={tags.filter((t) => t.toLowerCase().includes(value.trim().toLowerCase())).map((t) => ({ value: t }))} />
            ) : (
              <Select id="chr-bulk-value" showSearch optionFilterProp="label" value={value || undefined}
                placeholder={edit === "issues" ? "Choose an issue" : "Choose a person"}
                onChange={(v: string) => { setValue(v); setPreview(undefined); }}
                options={edit === "issues" ? claims : people.map((p) => ({ value: String(p.id), label: `${p.name}${p.role ? ` · ${p.role}` : ""}` }))} />
            )}
            {edit === "people" && mode === "add" && (
              <>
                <label className="field-label" htmlFor="chr-bulk-role">Role in the events</label>
                <Select id="chr-bulk-role" value={role} onChange={(v) => { setRole(v); setPreview(undefined); }} options={ROLES} />
              </>
            )}
            <Button size="small" disabled={!current} loading={check.isPending} onClick={() => current && check.mutate(current)}>
              Preview
            </Button>
          </>
        )}
        <p role="status" className="note">
          {preview ? outcomeText(preview, verbs[edit]) : check.isPending ? "Checking…" : "Preview shows what will change before anything is saved."}
        </p>
        <p className="note">
          {edit === "restore"
            ? "You can undo this change."
            : "Events a filed pleading or a frozen binder edition cites are left as they are. You can undo this change."}
        </p>
      </div>
    </Modal>
  );
}

function MergeModal({ code, ids, rows, onClose, onDone }: {
  code: string; ids: number[]; rows: ChronEvent[]; onClose: () => void; onDone: (r: MergeResult) => void;
}) {
  const [preview, setPreview] = useState<MergeResult>();
  const [error, setError] = useState<string>();
  const byId = new Map(rows.map((r) => [r.id, r]));
  const key = ids.join(",");
  useEffect(() => {
    gridApi.merge(code, key.split(",").map(Number), true).then(setPreview, (e: Error) => setError(e.message));
  }, [code, key]);
  const apply = useMutation({ mutationFn: () => gridApi.merge(code, ids), onSuccess: onDone, onError: (e: Error) => setError(e.message) });
  const [base, ...others] = ids;
  const name = (id: number) => {
    const e = byId.get(id);
    return e ? `${dateText(e.date_label)} · ${e.description}` : `Event ${id}`;
  };
  return (
    <Modal open title={`Merge ${eventCount(ids.length)}`} destroyOnHidden onCancel={onClose} okText="Merge"
      okButtonProps={{ disabled: !preview || !!error, loading: apply.isPending }} onOk={() => apply.mutate()}>
      <div className="form-rows chr-bulk-form">
        <p><strong>Keeps:</strong> {name(base)}</p>
        <p className="note">The first event you ticked keeps its date and wording.</p>
        <div><strong>Merged into it and archived:</strong>
          <ul>{others.map((id) => <li key={id}>{name(id)}</li>)}</ul>
        </div>
        <p role="status">
          {error ? <span role="alert">{error}</span> : preview
            ? `Moves ${preview.accounts} account${preview.accounts === 1 ? "" : "s"}; adds ${preview.people} people, ${preview.issues} issue${preview.issues === 1 ? "" : "s"} and ${preview.tags} tag${preview.tags === 1 ? "" : "s"}; keeps ${preview.notes} note${preview.notes === 1 ? "" : "s"}.`
            : "Checking…"}
        </p>
        <p className="note">
          Merge is refused when a filed pleading or a frozen binder edition cites any of these events. You can undo it.
        </p>
      </div>
    </Modal>
  );
}
