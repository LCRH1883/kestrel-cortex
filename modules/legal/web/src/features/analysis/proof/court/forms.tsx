import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Input, Select, type SelectProps } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { applicationsUrl } from "@caseorg/ui/links/urls";
import { updateOrderTerm } from "../../../applications/api";
import { EMPTY_PINPOINT, pinpointBody, pinpointDraft, pinpointReady, type PinpointDraft } from "../../../applications/pinpoint";
import { PinpointFields } from "../../../applications/PinpointFields";
import "../../../applications/applications.css";
import { reliefApi, reliefKey } from "../../../case/relief/api";
import { Buttons, FormShell, parseRef, refOptions, WriteError } from "../forms/common";
import { shorten, type PickerData } from "../mutations";
import { courtApi, courtKey, type CourtTarget, type CourtTargetKind, type ReliefRecord, type RulingRecord } from "./api";

export const useCourtRecords = (code: string) => useQuery({ queryKey: courtKey(code), queryFn: () => courtApi.records(code) });

const asTarget = (ref: string): CourtTarget => {
  const { kind, id } = parseRef(ref);
  return { kind: kind as CourtTargetKind, id };
};

function targetOptions(data: PickerData, kinds: CourtTargetKind[], relief: ReliefRecord[]) {
  return [
    { label: "Allegations", options: data.claims.map((c) => ({ value: `claim:${c.id}`, label: `${c.local_id} · ${shorten(c.title)}` })), kind: "claim" },
    { label: `Legal elements${data.claim ? ` of ${data.claim.local_id}` : ""}`, options: data.elements.map((e) => ({ value: `element:${e.id}`, label: shorten(e.label) })), kind: "element" },
    ...refOptions(data, ["prop"]).map((g) => ({ ...g, kind: "prop" })),
    ...refOptions(data, ["inference"]).map((g) => ({ ...g, kind: "inference" })),
    { label: "Relief sought", options: relief.map((r) => ({ value: `relief:${r.id}`, label: `${r.local_id} · ${shorten(r.wording)}` })), kind: "relief" },
  ].filter((g) => g.options.length && kinds.includes(g.kind as CourtTargetKind)).map(({ label, options }) => ({ label, options }));
}

function Picker({ label, value, onChange, options, loading }: {
  label: string;
  value?: string;
  onChange: (v?: string) => void;
  options: SelectProps<string>["options"];
  loading?: boolean;
}) {
  return (
    <div>
      <div className="pfi-sub">{label}</div>
      <Select size="small" showSearch allowClear optionFilterProp="label" aria-label={label} placeholder="Choose…" loading={loading}
        className="an-wide" popupMatchSelectWidth={false} value={value} onChange={(v?: string) => onChange(v)} options={options} />
    </div>
  );
}

const Note = ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
  <div>
    <div className="pfi-sub">Note (optional)</div>
    <Input.TextArea size="small" aria-label="Note on this link" autoSize={{ minRows: 1, maxRows: 6 }} maxLength={5000} value={value}
      onChange={(e) => onChange(e.target.value)} />
  </div>
);

interface FormProps {
  code: string;
  data: PickerData;
  target?: string;
  /** The records just joined, as node ids. */
  onDone: (joined: string[]) => void;
  onCancel: () => void;
}

/** Link existing relief to the allegation it is claimed under, a legal element, or a factual proposition. */
export function ReliefLinkForm({ code, data, target: first, relief: firstRelief, onDone, onCancel }: FormProps & { relief?: string }) {
  const qc = useQueryClient();
  const records = useCourtRecords(code);
  const [relief, setRelief] = useState(firstRelief);
  const [target, setTarget] = useState(first);
  const [note, setNote] = useState("");
  const items = records.data?.relief ?? [];
  const isClaim = !!target?.startsWith("claim:");
  const save = useMutation({
    mutationFn: async () => {
      const to = asTarget(target!);
      if (to.kind !== "claim") return void (await courtApi.addBasis(code, { relief: relief!, target: to, note: note.trim() }));
      const claim = data.claims.find((c) => c.id === to.id);
      // Read again so claims somebody added meanwhile are kept.
      const row = (await reliefApi.list(code)).find((r) => r.local_id === relief);
      if (!claim || !row) throw new Error("That record is no longer in this case.");
      const claims = row.claims.map((c) => c.local_id);
      if (!claims.includes(claim.local_id)) await reliefApi.update(code, row.local_id, { claims: [...claims, claim.local_id] });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: reliefKey(code) });
      onDone([target!, `relief:${items.find((r) => r.local_id === relief)?.id}`]);
    },
  });
  if (records.isSuccess && items.length === 0)
    return (
      <div className="an-pad">
        <p>No relief is recorded in this case yet. Add it under <RefLink to={`/c/${code}/case/relief`}>Relief sought</RefLink>, then link it here.</p>
        <Buttons saving={false} disabled label="Link" onCancel={onCancel} />
      </div>
    );
  return (
    <FormShell label="Link relief" onSubmit={() => relief && target && save.mutate()}>
      <Picker label="Relief sought" value={relief} onChange={setRelief} loading={records.isPending}
        options={items.map((r) => ({ value: r.local_id, label: `${r.local_id} · ${shorten(r.wording)}` }))} />
      <Picker label="It rests on" value={target} onChange={setTarget} options={targetOptions(data, ["claim", "element", "prop"], [])} />
      {!isClaim && <Note value={note} onChange={setNote} />}
      <p className="an-note">An element is a legal basis; a proposition is a factual basis. The link does not mean that the relief will be granted.</p>
      <WriteError error={save.error ?? records.error} />
      <Buttons saving={save.isPending} disabled={!relief || !target} label="Link" onCancel={onCancel} />
    </FormShell>
  );
}

/** Link something the court decided. A ruling without its document, page or paragraph, and scope is completed first. */
export function RulingLinkForm({ code, data, target: first, term: firstTerm, onDone, onCancel }: FormProps & { term?: number }) {
  const qc = useQueryClient();
  const records = useCourtRecords(code);
  const [term, setTerm] = useState<string | undefined>(firstTerm ? String(firstTerm) : undefined);
  const [target, setTarget] = useState(first);
  const [note, setNote] = useState("");
  const [draft, setDraft] = useState<PinpointDraft>(EMPTY_PINPOINT);
  const rulings = (records.data?.rulings ?? []).filter((r) => r.decided);
  const chosen: RulingRecord | undefined = rulings.find((r) => String(r.id) === term);
  const needs = !!chosen?.missing;
  const save = useMutation({
    mutationFn: async () => {
      if (needs) {
        await updateOrderTerm(code, chosen!.application_id, chosen!.id, pinpointBody(draft));
        await qc.invalidateQueries({ queryKey: courtKey(code) });
        qc.invalidateQueries({ queryKey: ["application", code, chosen!.application_id] });
      }
      await courtApi.addRulingLink(code, { term_id: chosen!.id, target: asTarget(target!), note: note.trim() });
    },
    onSuccess: () => onDone([target!]),
  });
  const ready = !!chosen && !!target && (!needs || pinpointReady(draft));
  if (records.isSuccess && rulings.length === 0)
    return (
      <div className="an-pad">
        <p>
          No finding or ruling is recorded in this case yet. In <RefLink to={applicationsUrl(code)}>Applications</RefLink>, open the
          application, choose <b>Record result</b> and add the court's words as a term.
        </p>
        <Buttons saving={false} disabled label="Link" onCancel={onCancel} />
      </div>
    );
  return (
    <FormShell label="Link a court ruling" onSubmit={() => ready && save.mutate()}>
      <Picker label="What the court decided" value={term} loading={records.isPending}
        onChange={(v) => {
          setTerm(v);
          const row = rulings.find((r) => String(r.id) === v);
          setDraft(row ? pinpointDraft(row) : EMPTY_PINPOINT);
        }}
        options={rulings.map((r) => ({ value: String(r.id), label: `${r.kind_label} · ${shorten(r.exact_text)}${r.missing ? " (place needed)" : ""}` }))} />
      {chosen && (
        <>
          <blockquote className="pfi-quote">{chosen.exact_text}</blockquote>
          <div className="cl-meta">{[chosen.where, chosen.context].filter(Boolean).join(" · ")}</div>
        </>
      )}
      {needs && (
        <div className="pfi-sources" role="group" aria-label="Where the court said it">
          <p className="an-note">{chosen!.missing}</p>
          <PinpointFields code={code} value={draft} onChange={setDraft} />
        </div>
      )}
      <Picker label="Link it to" value={target} onChange={setTarget}
        options={targetOptions(data, ["claim", "element", "prop", "inference", "relief"], records.data?.relief ?? [])} />
      <Note value={note} onChange={setNote} />
      <p className="an-note">The ruling is the court's. The link is yours, and is saved as “proposed”.</p>
      <WriteError error={save.error ?? records.error} />
      <Buttons saving={save.isPending} disabled={!ready} label="Link" onCancel={onCancel} />
    </FormShell>
  );
}
