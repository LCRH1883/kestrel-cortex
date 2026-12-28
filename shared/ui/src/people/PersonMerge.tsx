import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Radio, Select, Spin } from "antd";
import { useEffect, useId, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "../shell/parts";
import { formatDateTime } from "../time/zoneTime";
import { peopleApi, type MergeResult, type MergeRows, type PersonBrief, type PersonKind } from "./api";

const fmt = (rows: MergeRows[]) => rows.map((r) => `${r.count} × ${r.what}${r.why ? ` (${r.why})` : ""}`);

/**
 * Two records that are one person: merge them (everything moves to the record you keep, nothing is deleted) and
 * undo a merge. Shows the merges this record was part of.
 */
export function PersonMerge({ partyId, name, kind, caseCode, mergedInto }: {
  partyId: number;
  name: string;
  kind: PersonKind;
  caseCode?: string;
  mergedInto?: number | null;
}) {
  const client = useQueryClient();
  const history = useQuery({ queryKey: ["person-merges", partyId], queryFn: () => peopleApi.merges(partyId) });
  const [open, setOpen] = useState(false);
  const undo = useMutation({
    mutationFn: (id: number) => peopleApi.undoMerge(id),
    onSuccess: () => client.invalidateQueries(),
  });
  const rows = history.data ?? [];
  return (
    <PanelSection title="Same person, recorded twice" count={rows.length || undefined}>
      <div className="person-merge">
        {mergedInto ? (
          <Alert
            type="info"
            showIcon
            title="This record was merged into another one."
            description="Everything recorded here moved there. Undo the merge below to separate them again."
          />
        ) : (
          <Button size="small" onClick={() => setOpen(true)}>
            Same person as…
          </Button>
        )}
        {undo.isError && <Alert type="error" showIcon title={(undo.error as Error).message} />}
        {rows.length > 0 && (
          <ul className="person-merge-history" aria-label="Merges">
            {rows.map((m) => (
              <li key={m.id}>
                <span>
                  {m.kind === "undo" ? "Undone: " : ""}
                  <b>{m.merged.name}</b> merged into <b>{m.kept.name}</b>
                </span>
                <span className="muted">
                  {formatDateTime(m.at)}
                  {m.by ? ` · ${m.by}` : ""}
                  {m.undone ? " · undone later" : ""}
                </span>
                {m.note && <span className="muted">{m.note}</span>}
                {m.kind === "merge" && !m.undone && (
                  <Button size="small" type="link" loading={undo.isPending} onClick={() => undo.mutate(m.id)}>
                    Undo this merge
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {open && <MergeDialog partyId={partyId} name={name} kind={kind} caseCode={caseCode} onClose={() => setOpen(false)} />}
      </div>
    </PanelSection>
  );
}

function MergeDialog({ partyId, name, kind, caseCode, onClose }: {
  partyId: number;
  name: string;
  kind: PersonKind;
  caseCode?: string;
  onClose: () => void;
}) {
  const fid = useId();
  const client = useQueryClient();
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [includeOther, setIncludeOther] = useState(false);
  const scopeProceeding = caseCode && !includeOther ? caseCode : undefined;
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(q.trim()), 250);
    return () => window.clearTimeout(t);
  }, [q]);
  const found = useQuery({
    queryKey: ["people-search", debounced, kind, scopeProceeding ?? "all"],
    queryFn: () => peopleApi.search(debounced, kind, scopeProceeding),
    enabled: debounced.length > 1,
  });
  const [other, setOther] = useState<PersonBrief>();
  const [keep, setKeep] = useState<"this" | "other">("this");
  const [note, setNote] = useState("");
  const pair = other && (keep === "this" ? { from: other.party_id, into: partyId } : { from: partyId, into: other.party_id });
  const preview = useQuery({
    queryKey: ["merge-preview", pair?.from, pair?.into],
    queryFn: () => peopleApi.merge(pair!.from, { into: pair!.into, dry_run: true }),
    enabled: !!pair,
    retry: false,
  });
  const run = useMutation({
    mutationFn: () => peopleApi.merge(pair!.from, { into: pair!.into, note }),
    onSuccess: () => {
      client.invalidateQueries();
      onClose();
    },
  });
  const keptName = keep === "this" ? name : other?.name;
  const goneName = keep === "this" ? other?.name : name;
  return (
    <Modal
      open
      title={`${name}: same person as…`}
      width={640}
      onCancel={onClose}
      destroyOnHidden
      okText="Merge"
      okButtonProps={{ disabled: !pair || !preview.data, loading: run.isPending }}
      onOk={() => run.mutate()}
    >
      <div className="person-merge-form">
        <label htmlFor={`${fid}-who`}>The other record</label>
        <Select
          id={`${fid}-who`}
          showSearch
          filterOption={false}
          placeholder="Type a name, number or email"
          onSearch={setQ}
          notFoundContent={found.isFetching ? <Spin size="small" /> : null}
          value={other?.party_id}
          onChange={(id) => setOther(found.data?.find((x) => x.party_id === id))}
          options={(found.data ?? [])
            .filter((x) => x.party_id !== partyId)
            .map((x) => ({ value: x.party_id, label: `${x.name}${x.short_name ? ` (${x.short_name})` : ""}` }))}
        />
        {caseCode && (
          <Checkbox
            checked={includeOther}
            onChange={(e) => {
              setIncludeOther(e.target.checked);
              setOther(undefined);
            }}
          >
            Include people from other cases
          </Checkbox>
        )}
        {other && (
          <>
            <span id={`${fid}-keep`}>Record to keep</span>
            <Radio.Group aria-labelledby={`${fid}-keep`} value={keep} onChange={(e) => setKeep(e.target.value)}>
              <Radio value="this">{name}</Radio>
              <Radio value="other">{other.name}</Radio>
            </Radio.Group>
            <label htmlFor={`${fid}-note`}>Why (optional)</label>
            <Input id={`${fid}-note`} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} />
          </>
        )}
        {preview.isFetching && <Spin />}
        {preview.isError && (
          <Alert type="error" showIcon title={preview.error instanceof ApiError ? preview.error.message : "Can't merge"} />
        )}
        {preview.data && <Preview result={preview.data} kept={keptName ?? ""} gone={goneName ?? ""} />}
        {run.isError && <Alert type="error" showIcon title={(run.error as Error).message} />}
      </div>
    </Modal>
  );
}

function Preview({ result, kept, gone }: { result: MergeResult; kept: string; gone: string }) {
  return (
    <div className="person-merge-preview" role="status">
      <p>
        Everything recorded for <b>{gone}</b> moves to <b>{kept}</b>, and “{gone}” is kept as one of their names.
        Nothing is deleted, and the merge can be undone.
      </p>
      <p className="muted">Moves: {result.moved.length ? fmt(result.moved).join("; ") : "nothing else"}.</p>
      {result.left.length > 0 && <p className="muted">Stays where it is: {fmt(result.left).join("; ")}.</p>}
    </div>
  );
}
