import { ArrowLeftOutlined, EyeOutlined, CloseOutlined, ExportOutlined, LinkOutlined, SearchOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Input, Modal, Popconfirm, Skeleton, theme } from "antd";
import { useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type EvidenceDetail, type EvidenceRelationship, type EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { EvidencePreview } from "./EvidencePreview";
import { Relationship } from "./Relationship";
import { FlagBadges } from "./FlagBadges";
import { linkChoices, linkPatch, matchesText, pickedEvidence } from "./evidenceList";
import { kindLabel } from "./kinds";
import { OPENS_NEW } from "../settings/newWindow";
import "./evidence.css";

export function useEvidenceList(code: string, enabled = true) {
  return useQuery({
    queryKey: ["evidence", code],
    queryFn: ({ signal }) => api<EvidenceRow[]>(`proceedings/${code}/evidence`, { signal }),
    enabled,
    refetchInterval: (q) =>
      q.state.data?.some((r) => ["pending", "running"].includes(r.version?.extraction?.status ?? "")) ? 3000 : false,
  });
}

type Item = Pick<EvidenceRow, "label" | "title" | "related_labels" | "related_types">;
type Props = { code: string; item: Item };

type Change = { label: string; relationship?: EvidenceRelationship } & (
  { other: string; remove?: boolean; edit?: boolean } | { others: string[] }
);
interface Saved { created: string[]; existing: string[] }

export function useChangeLink(code: string) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (change: Change): Promise<Saved> => {
      const path = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(change.label)}/links`;
      const { relationship } = change;
      if ("others" in change) {
        return api<Saved>(path, { method: "POST", body: JSON.stringify({ labels: change.others, relationship }) });
      }
      const { other, remove } = change;
      if (change.edit) {
        await api(`${path}/${encodeURIComponent(other)}`, { method: "PATCH", body: JSON.stringify({ relationship }) });
        return { created: [], existing: [] };
      }
      if (remove) {
        await api<void>(`${path}/${encodeURIComponent(other)}`, { method: "DELETE" });
        return { created: [], existing: [] };
      }
      const { created } = await api<{ created: boolean }>(path, {
        method: "POST", body: JSON.stringify({ label: other, relationship }),
      });
      return created ? { created: [other], existing: [] } : { created: [], existing: [other] };
    },
    onSuccess: ({ created, existing }, change) => {
      // Use the endpoints submitted, even if selection changed during a background refresh.
      const { label } = change;
      const remove = "remove" in change && !!change.remove;
      const others = "others" in change ? [...created, ...existing] : [change.other];
      const patch = linkPatch(label, others, remove, change.relationship, existing);
      qc.setQueryData<EvidenceRow[]>(["evidence", code], (rows) => rows?.map(patch));
      for (const id of [label, ...others]) {
        qc.setQueryData<EvidenceDetail>(["evidence", code, id], (row) => row && patch(row));
      }
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      const added = created.length;
      message.success({
        key: JSON.stringify([code, ...[label, ...others].sort()]),
        content: remove ? "Link removed. Both items are unchanged." :
          "edit" in change && change.edit ? "Relationship updated." :
          !added ? "These items are already linked." :
          "other" in change ? `Linked ${label} and ${change.other}` :
          `Added ${added} ${added === 1 ? "link" : "links"} to ${label}.`,
      });
    },
    onError: (err, change) => {
      // Group errors stay in the preview so the user can review the affected selection.
      if ("other" in change) message.error(err.message);
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
    },
  });
}

export function LinkEvidenceModal({ code, label, onClose, onLinked }: {
  code: string; label: string; onClose: () => void; onLinked?: () => void;
}) {
  const { token } = theme.useToken();
  const [preview, setPreview] = useState<string>();
  const trigger = useRef<HTMLButtonElement | null>(null);
  const [search, setSearch] = useState("");
  const [relationship, setRelationship] = useState<EvidenceRelationship>("related");
  const [labels, setLabels] = useState<string[]>([]);
  const list = useEvidenceList(code);
  const change = useChangeLink(code);
  const busy = change.isPending;
  const rows = list.isSuccess ? list.data : [];
  const current = rows.find((r) => r.label === label && !r.area);
  const linked = new Set(current?.related_labels);
  const choices = linkChoices(rows, label, [...linked], search);
  const matches = search.trim() ? rows.filter((r) => linked.has(r.label) && matchesText(r, search)) : [];
  const inspecting = rows.find((r) => r.label === preview && !r.area);
  const selected = new Set(labels);
  const { picked } = pickedEvidence(rows, labels);
  // Keep the original IDs until explicitly reviewed. Never submit a silently shortened selection.
  const stale = picked.length !== labels.length;
  const count = picked.filter((r) => !linked.has(r.label)).length;
  const limit = labels.length >= 99;
  const canSave = !!current && !list.isError && !busy && !stale;
  const done = () => { onLinked?.(); onClose(); };

  function update(next: string[]) {
    change.reset();
    setLabels(next);
  }
  function remove(id: string) {
    update(labels.filter((label) => label !== id));
  }
  function submit() {
    if (!canSave || !count || labels.length > 99) return;
    change.mutate({ label, others: labels, relationship }, { onSuccess: done });
  }
  function back() {
    setPreview(undefined);
    requestAnimationFrame(() => trigger.current?.focus());
  }
  function previewButton(row: EvidenceRow) {
    return <Button size="small" type="link" icon={<EyeOutlined aria-hidden />}
      aria-label={`Preview ${row.label}`} disabled={busy} onClick={(e) => {
        trigger.current = e.currentTarget as HTMLButtonElement;
        setPreview(row.label);
      }}>Preview</Button>;
  }
  function linkButton(row: EvidenceRow) {
    return <Button size="small" aria-label={`Link ${row.label}`}
      loading={busy && "other" in change.variables && change.variables.other === row.label}
      disabled={!canSave} onClick={() => change.mutate({ label, other: row.label, relationship }, { onSuccess: done })}>
      Link
    </Button>;
  }
  // Inspecting a candidate must leave the current search and the draft intact.
  function candidate(row: EvidenceRow) {
    return <>
      <RefLink to={evidenceUrl(code, row.label)} newTab className="mono" title={OPENS_NEW}>
        {row.label} <ExportOutlined aria-label={OPENS_NEW} />
      </RefLink> {row.title || row.version?.original_name}
    </>;
  }
  return (
    <Modal open title={`Link evidence to ${label}`} width={640} className="ev-link-modal"
      zIndex={token.zIndexPopupBase + 200}
      onCancel={() => { if (!busy) onClose(); }} closable={!busy} keyboard={!busy} mask={{ closable: !busy }}
      footer={labels.length ? <div className="ev-picker-actions">
        <span role="status">{picked.length} selected{picked.length > count && ` · ${picked.length - count} already linked`}</span>
        <Button disabled={busy} onClick={onClose}>Cancel</Button>
        <Button type="primary" loading={busy} disabled={!canSave || !count} onClick={submit}>
          {count ? `Create ${count} ${count === 1 ? "link" : "links"}` : "No new links"}
        </Button>
      </div> : null}>
      <div className="ev-picker">
        <div>
          <strong>{current?.title}</strong>
          <div className="ev-link-sentence">
            <span className="mono">{label}</span>
            <Relationship source={label} target="each new file" value={relationship} disabled={busy} onChange={setRelationship} />
            {preview && !labels.length ? preview : "each new file"}
          </div>
          <div className="note">Links stay in {code}. Files and permissions stay the same.</div>
        </div>
        {preview && <div className="ev-inspect">
          <div className="ev-inspect-head">
            <Button autoFocus size="small" icon={<ArrowLeftOutlined aria-hidden />} onClick={back}>Back to matches</Button>
            {inspecting && current && !list.isError && (linked.has(preview) ? <span>Already linked</span> :
              !labels.length ? linkButton(inspecting) :
              <Checkbox checked={selected.has(preview)} disabled={busy || (limit && !selected.has(preview))}
                onChange={(e) => e.target.checked ? update([...labels, preview]) : remove(preview)}>Select {preview}</Checkbox>)}
          </div>
          {inspecting && current && !list.isError ? <>
            <div>{candidate(inspecting)} <FlagBadges flags={inspecting.flags} /></div>
            <EvidencePreview code={code} label={preview} version={inspecting.version} compact />
          </> : <Alert type="warning" title="This preview is no longer available." />}
        </div>}
        <div className="ev-candidates" hidden={!!preview}>
          <Input autoFocus prefix={<SearchOutlined aria-hidden />} value={search} allowClear disabled={busy}
            aria-label="Search evidence to link" placeholder="Search by label, title, file name or source"
            onChange={(e) => setSearch(e.target.value)} />
          {list.isPending ? <Skeleton active /> : list.isError ?
            <Alert type="error" title={list.error.message} action={<Button onClick={() => list.refetch()}>Retry</Button>} /> :
            !current ? <Alert type="warning" title="This item is no longer available." /> :
            !choices.length && !matches.length ? <div role="status" className="empty-line">
              {search.trim() ? "No items match. Try another search." :
                rows.length < 2 ? "Add another evidence item to this case first." : "All other items are already linked."}
            </div> :
            <div>
              {!!choices.length && <div className="ev-picker-hint">
                {limit ? "99 files selected. Remove one to add another." :
                  labels.length ? "Keep searching or check more files." : "Link one file now or check several to link together."}
              </div>}
              <ul className="ev-link-options" aria-label="Evidence matches" key={search}>
                {matches.map((r) => (
                  <li key={r.label}>
                    <div>
                      {candidate(r)}
                      <FlagBadges flags={r.flags} />
                    </div>
                    <div className="ev-candidate-actions">
                      {previewButton(r)}
                      <span className="note" role="status">Already linked</span>
                    </div>
                  </li>
                ))}
                {choices.map((r) => (
                  <li key={r.label} className={selected.has(r.label) ? "ev-choice-checked" : undefined}>
                    <Checkbox aria-label={`Select ${r.label} to link`} checked={selected.has(r.label)}
                      disabled={busy || (limit && !selected.has(r.label))}
                      onChange={(e) => e.target.checked ? update([...labels, r.label]) : remove(r.label)} />
                    <div>
                      {candidate(r)}
                      <div className="note">{[kindLabel(r.kind), r.received_from, r.received_on].filter(Boolean).join(" · ")}</div>
                      <FlagBadges flags={r.flags} />
                    </div>
                    <div className="ev-candidate-actions">
                      {previewButton(r)}
                      {!labels.length && linkButton(r)}
                    </div>
                  </li>
                ))}
              </ul>
            </div>}
        </div>
        {!!picked.length && current && <ul className="ev-picked" aria-label="Files selected to link">
          {picked.map((row) => <li key={row.label}>
            <span><strong>{row.label}</strong> {row.title || row.version?.original_name}
              {linked.has(row.label) && " · Already linked"}<FlagBadges flags={row.flags} /></span>
            <Button size="small" type="text" aria-label={`Deselect ${row.label}`} disabled={busy}
              icon={<CloseOutlined aria-hidden />} onClick={() => remove(row.label)} />
          </li>)}
        </ul>}
        {stale && current && <Alert type="warning" title="A selected file is no longer available."
          action={<Button disabled={busy} onClick={() => update(picked.map((r) => r.label))}>Remove unavailable</Button>} />}
        {change.isError && "others" in change.variables && <Alert type="error" showIcon title={change.error.message} />}
      </div>
    </Modal>
  );
}

export const relatedListUrl = (code: string, label: string) =>
  `/c/${code}/evidence?view=all&related=${encodeURIComponent(label)}`;

export function RelatedEvidence({ code, item, onLink }: Props & { onLink?: (label: string) => void }) {
  const [open, setOpen] = useState(false);
  const list = useEvidenceList(code, !!item.related_labels?.length);
  const current = list.data?.find((r) => r.label === item.label) ?? item;
  const linked = current.related_labels ?? [];
  const change = useChangeLink(code);
  const [params] = useSearchParams();
  const group = list.data?.find((r) => r.label === params.get("related"));
  function relatedUrl(label: string) {
    const inGroup = group && (group.label === label || group.related_labels?.includes(label));
    return evidenceUrl(code, label) + (inGroup ? `?${params}` : "");
  }
  const related = new Set(linked);
  const matches = list.data?.filter((r) => related.has(r.label)) ?? [];
  return (
    <PanelSection title="Related evidence" count={linked.length} extra={
      <Button size="small" icon={<LinkOutlined aria-hidden />} onClick={() => onLink ? onLink(item.label) : setOpen(true)}>Link evidence</Button>
    }>
      {open && <LinkEvidenceModal code={code} label={item.label} onClose={() => setOpen(false)} />}
      {!linked.length ? <p className="note">Connect this item to another file in {code}.</p> :
        list.isPending ? <Skeleton active paragraph={{ rows: 1 }} /> :
        list.isError ? <Alert type="error" title={list.error.message} action={<Button onClick={() => list.refetch()}>Retry</Button>} /> :
        <>
          <RefLink className="ev-together" to={relatedListUrl(code, item.label)}>Show together in list</RefLink>
          <ul className="ev-link-options" aria-label="Related evidence">
            {matches.map((row) => (
              <li key={row.label}>
                <div>
                  <div className="ev-link-sentence">
                    <span className="mono">{item.label}</span>
                    <Relationship source={item.label} target={row.label} value={current.related_types?.[row.label]}
                      disabled={change.isPending}
                      onChange={(relationship) => change.mutate({ label: item.label, other: row.label, relationship, edit: true })} />
                  </div>
                  <RefLink to={relatedUrl(row.label)}>
                    <span className="mono">{row.label}</span> {row.title}
                  </RefLink>
                  <FlagBadges flags={row.flags} />
                </div>
                <Popconfirm title={`Unlink ${row.label}?`} description="Both items stay in the case."
                  okText="Unlink" onConfirm={() => change.mutate({ label: item.label, other: row.label, remove: true })}>
                  <Button size="small" type="text" disabled={change.isPending} aria-label={`Unlink ${row.label}`}>Unlink</Button>
                </Popconfirm>
              </li>
            ))}
          </ul>
        </>}
    </PanelSection>
  );
}
