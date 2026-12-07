import { Alert, Button, Input, Select } from "antd";
import type { ReactNode } from "react";
import { TextAction } from "../../../claims/ui";
import { errorText, isStale, shorten, SOURCE_DIRECTIONS, useLabel, type PickerData, type PremiseKind, type SourceDirection } from "../mutations";

/** A docked form in the right panel: plain, no card. Enter in a single-line field submits. */
export function FormShell({ label, onSubmit, children }: { label: string; onSubmit: () => void; children: ReactNode }) {
  return (
    <form
      className="pfi-form"
      aria-label={label}
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      {children}
    </form>
  );
}

export function Buttons({ saving, disabled, label, onCancel }: { saving: boolean; disabled?: boolean; label: string; onCancel: () => void }) {
  return (
    <div className="pfi-buttons">
      <Button size="small" onClick={onCancel}>
        Cancel
      </Button>
      <Button size="small" type="primary" htmlType="submit" loading={saving} disabled={disabled}>
        {label}
      </Button>
    </div>
  );
}

/** A server error in words. A stale revision offers to reload instead of overwriting someone else's change. */
export function WriteError({ error, onReload }: { error: unknown; onReload?: () => void }) {
  if (!error) return null;
  if (isStale(error))
    return (
      <Alert
        type="warning"
        showIcon
        role="alert"
        title="This record changed since you opened it. Nothing was saved."
        action={onReload && <Button size="small" onClick={onReload}>Reload</Button>}
      />
    );
  return <Alert type="error" showIcon role="alert" title={errorText(error)} />;
}

export function PartySelect({ parties, value, onChange, label = "Put forward by", none = "My working step (no party)" }: {
  parties: PickerData["parties"];
  value: number | null;
  onChange: (v: number | null) => void;
  label?: string;
  none?: string;
}) {
  return (
    <Select
      size="small"
      allowClear
      aria-label={label}
      placeholder={none}
      style={{ width: "100%" }}
      value={value ?? undefined}
      onChange={(v?: number) => onChange(v ?? null)}
      options={parties.map((p) => ({ value: p.id, label: `${p.short_name || p.name} (${p.role_label})` }))}
    />
  );
}

/** Node-style value for a premise or challenger: "prop:12", "use:30", "inference:4", "argument:2". */
export type RefValue = `${"prop" | "use" | "inference" | "argument"}:${number}`;

export function parseRef(v: string): { kind: string; id: number } {
  const i = v.indexOf(":");
  return { kind: v.slice(0, i), id: Number(v.slice(i + 1)) };
}

export function refOptions(data: PickerData, kinds: ("prop" | "use" | "inference" | "argument")[], exclude: Set<string> = new Set()) {
  const groups = [];
  if (kinds.includes("prop"))
    groups.push({
      label: "Propositions",
      options: data.propositions
        .filter((p) => !exclude.has(`prop:${p.id}`))
        .map((p) => ({ value: `prop:${p.id}`, label: `${p.local_id} · ${shorten(p.text)}` })),
    });
  if (kinds.includes("use"))
    groups.push({
      label: "Evidence uses",
      options: data.uses.filter((u) => !exclude.has(`use:${u.id}`)).map((u) => ({ value: `use:${u.id}`, label: useLabel(u) })),
    });
  if (kinds.includes("inference"))
    groups.push({
      label: "Reasoning steps",
      options: data.steps
        .filter((s) => !exclude.has(`inference:${s.id}`))
        .map((s) => ({ value: `inference:${s.id}`, label: `${s.local_id} · ${shorten(s.reasoning)}` })),
    });
  if (kinds.includes("argument"))
    groups.push({
      label: "Arguments",
      options: data.arguments
        .filter((a) => !exclude.has(`argument:${a.id}`))
        .map((a) => ({ value: `argument:${a.id}`, label: `${a.title} (${a.side_label}${a.party ? `, ${a.party.short_name || a.party.name}` : ""})` })),
    });
  return groups.filter((g) => g.options.length);
}

/** Label for a node-style ref from the picker data (for premise rows in a draft). */
export function refLabel(data: PickerData, v: string): string {
  const { kind, id } = parseRef(v);
  if (kind === "prop") {
    const p = data.propositions.find((x) => x.id === id);
    return p ? `${p.local_id} · ${shorten(p.text)}` : `Proposition ${id}`;
  }
  if (kind === "use") {
    const u = data.uses.find((x) => x.id === id);
    return u ? useLabel(u) : `Evidence use ${id}`;
  }
  if (kind === "inference") {
    const s = data.steps.find((x) => x.id === id);
    return s ? `${s.local_id} · ${shorten(s.reasoning)}` : `Reasoning step ${id}`;
  }
  const a = data.arguments.find((x) => x.id === id);
  return a ? a.title : `Argument ${id}`;
}

export function RefPicker({ data, kinds, exclude, value, onChange, label, placeholder }: {
  data: PickerData;
  kinds: ("prop" | "use" | "inference" | "argument")[];
  exclude?: Set<string>;
  value?: string;
  onChange: (v?: string) => void;
  label: string;
  placeholder: string;
}) {
  return (
    <Select
      size="small"
      showSearch
      allowClear
      optionFilterProp="label"
      aria-label={label}
      placeholder={placeholder}
      style={{ width: "100%" }}
      value={value}
      onChange={(v?: string) => onChange(v)}
      options={refOptions(data, kinds, exclude)}
      popupMatchSelectWidth={false}
    />
  );
}

export const PREMISE_KINDS: PremiseKind[] = ["prop", "use", "inference"];

export interface SourceDraft {
  useId: number;
  direction: SourceDirection;
  explanation: string;
}

/** Cited sources (evidence uses) with a direction and a short explanation each. */
export function SourcesEditor({ data, value, onChange }: { data: PickerData; value: SourceDraft[]; onChange: (v: SourceDraft[]) => void }) {
  const taken = new Set(value.map((s) => `use:${s.useId}`));
  return (
    <div className="pfi-sources">
      {value.length === 0 && <div className="an-none">No source cited yet.</div>}
      {value.map((s, i) => (
        <div key={s.useId} className="pfi-source">
          <div className="pfi-source-head">
            <span className="pfi-grow">{refLabel(data, `use:${s.useId}`)}</span>
            <TextAction aria-label="Remove cited source" onClick={() => onChange(value.filter((_, j) => j !== i))}>
              Remove
            </TextAction>
          </div>
          <div className="pfi-inline">
            <Select
              size="small"
              aria-label="How the source bears on it"
              value={s.direction}
              style={{ width: 130 }}
              options={SOURCE_DIRECTIONS}
              onChange={(d: SourceDirection) => onChange(value.map((x, j) => (j === i ? { ...x, direction: d } : x)))}
            />
            <Input
              size="small"
              aria-label="Why this source"
              placeholder="Why this passage (optional)"
              value={s.explanation}
              onChange={(e) => onChange(value.map((x, j) => (j === i ? { ...x, explanation: e.target.value } : x)))}
            />
          </div>
        </div>
      ))}
      <RefPicker
        data={data}
        kinds={["use"]}
        exclude={taken}
        label="Cite a source"
        placeholder="Cite a source passage (evidence use)…"
        value={undefined}
        onChange={(v) => v && onChange([...value, { useId: parseRef(v).id, direction: "supports", explanation: "" }])}
      />
    </div>
  );
}

export const sourcesBody = (s: SourceDraft[]) =>
  s.map((x) => ({ evidence_use_id: x.useId, direction: x.direction, explanation: x.explanation.trim() }));

/** The standing reminder on every reasoning form. */
export function NotAFinding({ children }: { children?: ReactNode }) {
  return (
    <p className="an-note pfi-notice">
      {children ??
        "Saved as “proposed”. A reasoning step records what someone puts forward; it is not a finding and does not decide the claim."}
    </p>
  );
}

export const directionWord = (d: string) => SOURCE_DIRECTIONS.find((x) => x.value === d)?.label ?? d;
