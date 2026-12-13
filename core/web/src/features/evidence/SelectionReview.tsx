import { CloseOutlined, DownOutlined } from "@ant-design/icons";
import { Alert, Button, Modal, Radio } from "antd";
import { useId, useState } from "react";
import type { EvidenceRelationship, EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { FlagBadges } from "./FlagBadges";
import { linkPlan } from "./evidenceList";
import { Relationship } from "./Relationship";
import { useChangeLink } from "./RelatedEvidence";

interface Selection {
  code: string;
  rows: EvidenceRow[];
  visible: Set<string>;
  detailsUrl: (label: string) => string;
}

function SelectionTitle({ row, visible, to, close }: {
  row: EvidenceRow; visible: Set<string>; to?: string; close?: () => void;
}) {
  const title = <><span className="mono">{row.label}</span> {row.title || row.version?.original_name}</>;
  return <>
    {to ? <RefLink to={to} onClick={close}>{title}</RefLink> : title}
    <FlagBadges flags={row.flags} />
    {!visible.has(row.label) && <span className="ev-filter-note">Outside current filters</span>}
  </>;
}

/** The same list of files, including filtered-out rows, is used for review and sharing. */
export function SelectedFiles({ detailsUrl, rows, visible, remove, close }: Selection & {
  remove?: (label: string) => void;
  close: () => void;
}) {
  return (
    <ul className="ev-link-options" aria-label={remove ? "Selected files" : "Items to share"}>
      {rows.map((r) => (
        <li key={r.label}>
          <div>
            <SelectionTitle row={r} visible={visible} to={detailsUrl(r.label)} close={close} />
          </div>
          {remove && <Button size="small" type="text" icon={<CloseOutlined aria-hidden />}
            aria-label={`Deselect ${r.label}`} onClick={() => remove(r.label)}>Deselect</Button>}
        </li>
      ))}
    </ul>
  );
}

export function ReviewSelection({ busy, remove, ...selection }: Selection & {
  busy: boolean; remove: (label: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const countId = useId();
  const { rows, visible } = selection;
  const hidden = rows.filter((r) => !visible.has(r.label)).length;
  const close = () => setOpen(false);
  return (
    <>
      <Button size="small" type="text" disabled={busy} onClick={() => setOpen(true)}
        aria-label="Review selected evidence" title="Review selected evidence" aria-haspopup="dialog" aria-describedby={countId}>
        <span role="status" id={countId} className="num">{rows.length} selected{hidden > 0 && ` · ${hidden} outside filters`}</span>
        <DownOutlined aria-hidden />
      </Button>
      {open && <Modal open title={`Selected evidence · ${rows.length}`} onCancel={close}
        footer={<Button type="primary" onClick={close}>Done</Button>}>
        <SelectedFiles {...selection} close={close} remove={(label) => {
          if (rows.length === 1) close();
          remove(label);
        }} />
      </Modal>}
    </>
  );
}

/** Choose one common endpoint. Each resulting pair remains independently removable. */
export function LinkSelectionModal({ code, rows, visible, labels, close, openItem }: Selection & {
  labels: string[]; close: () => void; openItem: (label: string) => void;
}) {
  const [relationship, setRelationship] = useState<EvidenceRelationship>("related");
  const [chosen, setChosen] = useState(labels[0]);
  const change = useChangeLink(code);
  const { source, targets, existing } = linkPlan(rows, chosen);
  const changed = !source || labels.length !== rows.length || rows.some((r, i) => r.label !== labels[i]);
  const count = targets.length;
  const busy = change.isPending;

  function submit() {
    if (changed || busy) return;
    if (!count) return openItem(chosen);
    // Revalidate the whole selection on the server, including any pre-existing links.
    const others = labels.filter((id) => id !== chosen);
    change.mutate({ label: chosen, others, relationship }, { onSuccess: () => openItem(chosen) });
  }

  return (
    <Modal open title="Link selected evidence" onCancel={() => { if (!busy) close(); }}
      okText={count ? `Create ${count} ${count === 1 ? "link" : "links"}` : "View links"}
      okButtonProps={{ disabled: changed }} confirmLoading={busy} cancelButtonProps={{ disabled: busy }}
      closable={!busy} onOk={submit}>
      {changed ? <Alert type="warning" showIcon title="The selection changed. Close and review the remaining files." /> :
        <>
          <p>Choose one file in {code}. Each other file will link directly to it. Permissions stay the same.</p>
          <Radio.Group value={chosen} onChange={(e) => { change.reset(); setChosen(e.target.value); }} disabled={busy}
            aria-label="File to link the others to" className="ev-link-group">
            {rows.map((r) => (
              <Radio key={r.label} value={r.label}>
                <span className="ev-group-row">
                  <span><SelectionTitle row={r} visible={visible} /></span>
                  <span className="ev-group-state">
                    {chosen === r.label ? "Link to this" : existing.has(r.label) ? "Already linked" : "New link"}
                  </span>
                </span>
              </Radio>
            ))}
          </Radio.Group>
          {!!count && <div className="ev-link-sentence">
            <span className="mono">{chosen}</span>
            <Relationship source={chosen} target="each new file" value={relationship} disabled={busy} onChange={setRelationship} />
            each new file
          </div>}
          <p className="note" role="status">
            {count ? `${chosen} will gain ${count} new ${count === 1 ? "link" : "links"}.` :
              `All selected files are already linked to ${chosen}.`}
          </p>
          {change.isError && <Alert type="error" showIcon title={change.error.message} />}
        </>}
    </Modal>
  );
}
