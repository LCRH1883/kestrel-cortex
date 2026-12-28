import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Modal, Popconfirm, Radio, Select } from "antd";
import { useId, useState } from "react";
import { PanelSection, PropertyList } from "@caseorg/ui/shell/parts";
import { PickProp, TextProp } from "./editProps";
import { thingsApi, type MergeResult, type Thing, type ThingInput } from "./api";
import { KIND_ORDER, kindName, mergeOptionLabel, parseAliases, type ThingKind } from "./thingWords";

/** Right panel: the thing's details, edited in place; removing it from the case, and merging two records of the same thing. */
export function ThingDetails({ code, thing, others, onGone }: {
  code: string;
  thing: Thing;
  others: Thing[];
  onGone: () => void;
}) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (change: ThingInput) => thingsApi.update(code, thing.id, change),
    onSuccess: () => client.invalidateQueries({ queryKey: ["things", code] }),
  });
  const remove = useMutation({
    mutationFn: () => thingsApi.remove(code, thing.id),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["things", code] });
      onGone();
    },
  });
  return (
    <div className="th-details">
      <PanelSection title="Details">
        <PropertyList>
          <PickProp<ThingKind> label="Kind" value={thing.kind} shown={kindName(thing.kind)} onSave={(kind) => save.mutate({ kind })}
            options={KIND_ORDER.map((k) => ({ value: k, label: kindName(k) }))} />
          <TextProp label="Name" value={thing.name} empty="Add a name" required maxLength={300} onSave={(name) => save.mutateAsync({ name })} />
          <TextProp label="Short name" value={thing.short_name} empty="Add a short name" maxLength={120}
            onSave={(short_name) => save.mutateAsync({ short_name })} />
          <TextProp label="Other names" name="Also known as" value={thing.aliases.join(", ")} empty="Add other names"
            placeholder="Separate names with commas" onSave={(v) => save.mutateAsync({ aliases: parseAliases(v) })} />
          <TextProp label="Address" area value={thing.address} empty="Add an address" onSave={(address) => save.mutateAsync({ address })} />
          <TextProp label="Notes" area value={thing.notes} empty="Add a note" onSave={(notes) => save.mutateAsync({ notes })} />
        </PropertyList>
        {save.isError && <Alert type="error" showIcon title={(save.error as Error).message} />}
      </PanelSection>
      {thing.other_cases > 0 && (
        <p className="panel-hint">Also in {thing.other_cases} other case{thing.other_cases === 1 ? "" : "s"}.</p>
      )}
      <ThingMergeSection code={code} thing={thing} others={others} />
      <PanelSection title="Remove" defaultOpen={false}>
        <p className="muted">
          Takes it out of this case and off this case’s events. Other cases keep it.
        </p>
        <Popconfirm title={`Remove ${thing.name} from this case?`} okText="Remove" onConfirm={() => remove.mutate()}>
          <Button size="small" danger loading={remove.isPending}>Remove from case</Button>
        </Popconfirm>
        {remove.isError && <Alert type="error" showIcon title={(remove.error as Error).message} />}
      </PanelSection>
    </div>
  );
}

function ThingMergeSection({ code, thing, others }: { code: string; thing: Thing; others: Thing[] }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const history = useQuery({
    queryKey: ["things", code, "merges", thing.id],
    queryFn: () => thingsApi.merges(code, thing.id),
  });
  const undo = useMutation({
    mutationFn: (id: number) => thingsApi.undoMerge(code, id),
    onSuccess: () => client.invalidateQueries({ queryKey: ["things", code] }),
  });
  const rows = history.data ?? [];
  return (
    <PanelSection title="Same thing, recorded twice" count={rows.length || undefined}>
      <Button size="small" onClick={() => setOpen(true)} disabled={others.length < 2}>Merge…</Button>
      {undo.isError && <Alert type="error" showIcon title={(undo.error as Error).message} />}
      {rows.length > 0 && (
        <ul className="th-merges" aria-label="Merges">
          {rows.map((m) => (
            <li key={m.id}>
              {m.kind === "undo" ? "Undone: " : ""}
              <b>{m.merged.name}</b> merged into <b>{m.kept.name}</b>
              {m.undone && <span className="muted"> · undone later</span>}
              {m.kind === "merge" && !m.undone && (
                <Button size="small" type="link" loading={undo.isPending} onClick={() => undo.mutate(m.id)}>
                  Undo
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {open && <MergeModal code={code} thing={thing} others={others} onClose={() => setOpen(false)} />}
    </PanelSection>
  );
}

function MergeModal({ code, thing, others, onClose }: {
  code: string;
  thing: Thing;
  others: Thing[];
  onClose: () => void;
}) {
  const fid = useId();
  const client = useQueryClient();
  const [otherId, setOtherId] = useState<number>();
  const [keep, setKeep] = useState<"this" | "other">("this");
  const other = others.find((t) => t.id === otherId);
  const pair = other && (keep === "this" ? { from: other.id, into: thing.id } : { from: thing.id, into: other.id });
  const preview = useQuery({
    queryKey: ["things", code, "merge-preview", pair?.from, pair?.into],
    queryFn: () => thingsApi.merge(code, pair!.from, pair!.into, true),
    enabled: !!pair,
    retry: false,
  });
  const run = useMutation({
    mutationFn: () => thingsApi.merge(code, pair!.from, pair!.into),
    onSuccess: () => {
      client.invalidateQueries({ queryKey: ["things", code] });
      onClose();
    },
  });
  return (
    <Modal open title={`${thing.name}: same thing as…`} width={560} onCancel={onClose} destroyOnHidden okText="Merge"
      okButtonProps={{ disabled: !preview.data, loading: run.isPending }} onOk={() => run.mutate()}>
      <div className="th-form">
        <label htmlFor={`${fid}-other`}>The other record</label>
        <Select id={`${fid}-other`} showSearch optionFilterProp="label" value={otherId} onChange={setOtherId}
          placeholder="Choose a place or thing"
          options={others.filter((t) => t.id !== thing.id).map((t) => ({
            value: t.id, label: mergeOptionLabel(t),
          }))} />
        {other && (
          <>
            <span id={`${fid}-keep`}>Record to keep</span>
            <Radio.Group aria-labelledby={`${fid}-keep`} value={keep} onChange={(e) => setKeep(e.target.value)}>
              <Radio value="this">{thing.name}</Radio>
              <Radio value="other">{other.name}</Radio>
            </Radio.Group>
          </>
        )}
        {preview.isError && <Alert type="error" showIcon title={(preview.error as Error).message} />}
        {preview.data && <Preview result={preview.data} />}
        {run.isError && <Alert type="error" showIcon title={(run.error as Error).message} />}
      </div>
    </Modal>
  );
}

function Preview({ result }: { result: MergeResult }) {
  const moved = result.moved.map((r) => `${r.count} × ${r.what}`).join("; ");
  return (
    <div role="status">
      <p>Every event link moves to the record you keep, and the other names become its aliases. Nothing is deleted,
        and the merge can be undone.</p>
      <p className="muted">Moves: {moved || "nothing else"}.</p>
      {result.aliases_added.length > 0 && <p className="muted">New names: {result.aliases_added.join(", ")}.</p>}
    </div>
  );
}
