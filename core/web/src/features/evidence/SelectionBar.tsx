import { AiIcon, BranchesOutlined, EditOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Modal } from "antd";
import { useState } from "react";
import type { EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import type { useAlsoUseIn } from "./alsoUseIn";
import { BulkDetails } from "./BulkDetails";
import { BulkCoding } from "./EvidenceCoding";
import { Relationship } from "./Relationship";
import { ReviewSelection, SelectedFiles } from "./SelectionReview";

type Use = ReturnType<typeof useAlsoUseIn>;

function ConnectPair({ use, clear, detailsUrl }: { use: Use; clear: () => void; detailsUrl: (id: string) => string }) {
  const { relationship, setRelationship } = use;
  const [label, other] = use.picked;
  return <>
    <div className="ev-link-sentence ev-pair">
      <RefLink className="mono" to={detailsUrl(label)}>{label}</RefLink>
      <Relationship source={label} target={other} value={relationship} disabled={use.busy} onChange={setRelationship} />
      <RefLink className="mono" to={detailsUrl(other)}>{other}</RefLink>
    </div>
    <Button size="small" type="primary" icon={<LinkOutlined aria-hidden />} loading={use.pair.isPending}
      disabled={use.busy} onClick={() => use.pair.mutate({ label, other, relationship }, { onSuccess: clear })}>Link selected</Button>
  </>;
}

/** What can be done with the ticked files. Connecting two files in this case and sending copies to another case are
 * separate actions; the ones used less often are under ⋯. */
export function SelectionBar({ use, shown, choose, detailsUrl, linkGroup, tags, askAi }: {
  use: Use;
  shown: EvidenceRow[];
  choose: (label: string) => void;
  detailsUrl: (label: string) => string;
  linkGroup: (labels: string[]) => void;
  /** Tags already on the ticked rows (offered for removal). */
  tags: string[];
  askAi: () => void;
}) {
  const { picked, code, selection, busy, review } = use;
  const [editing, setEditing] = useState(false);
  if (!picked.length && !review) return null;
  const changed = review && (review.labels.length !== picked.length ||
    review.labels.some((id, index) => picked[index] !== id) ||
    !use.choices.some((c) => c.code === review.target.code));
  const visible = new Set(shown.map((r) => r.label));
  const files = { rows: selection.picked, code, visible, detailsUrl };
  const clear = () => use.setPicked([]);
  return (
    <div className="bulk-bar ev-bulk" role="group" aria-label="Selected evidence">
      {review && (
        <Modal open title={`Send copy of ${review.labels.length} items to ${review.target.code}?`}
          okText={`Send copy to ${review.target.code}`} okButtonProps={{ disabled: changed || busy }}
          confirmLoading={use.sharing} cancelButtonProps={{ disabled: busy }} closable={!busy}
          onCancel={() => { if (!busy) use.setReview(undefined); }}
          onOk={() => { if (!changed) use.share(review.labels, review.target); }}>
          {changed ? <Alert type="warning" title="The selection or target case changed. Cancel and review it again." /> :
            <>
              <p>An independent copy of each file will be stored in <strong>{review.target.name}</strong>’s own
                evidence storage with its own item number. Privilege and restriction safeguards are carried over;
                evidence links, notes, and future changes stay separate in {code}.</p>
              <SelectedFiles {...files} close={() => use.setReview(undefined)} />
            </>}
        </Modal>
      )}
      {!!picked.length && <>
        <ReviewSelection {...files} busy={busy} remove={(id) => use.setPicked((ids) => ids.filter((v) => v !== id))} />
        {(picked.length === 1 || selection.linked) && selection.picked.map((row) => (
          <RefLink key={row.label} className="mono" to={detailsUrl(row.label)} title={row.title}>{row.label}</RefLink>
        ))}
        {picked.length === 1 && (
          <Button size="small" disabled={busy} icon={<LinkOutlined aria-hidden />} onClick={() => choose(picked[0])}>Link evidence…</Button>
        )}
        {picked.length === 2 && (selection.linked
          ? <RefLink to={detailsUrl(picked[0])} onClick={clear}>Already linked · View link</RefLink>
          : <ConnectPair use={use} clear={clear} detailsUrl={detailsUrl} />)}
        {picked.length > 2 && (picked.length <= 100 ? (
          <Button size="small" type="primary" icon={<LinkOutlined aria-hidden />} disabled={busy}
            onClick={() => linkGroup(picked)}>Link selected…</Button>
        ) : <span>Select up to 100 files to link at once.</span>)}
        <BulkCoding code={code} labels={picked} disabled={busy} present={tags} />
        <BulkDetails code={code} labels={picked} disabled={busy} open={editing} setOpen={setEditing} />
        <MoreMenu label="More actions for the selected files" items={[
          { key: "details", label: "Edit details…", icon: <EditOutlined />, disabled: busy, onSelect: () => setEditing(true) },
          { key: "ai", label: "Ask AI…", icon: <AiIcon />, onSelect: askAi },
          ...(use.choices.length ? [{
            key: "copy", label: "Send copy to", icon: <BranchesOutlined />, disabled: busy,
            children: use.choices.map((c) => ({
              key: `copy-${c.code}`, label: `${c.code} · ${c.name}${c.linked ? " (linked)" : ""}`,
              onSelect: () => use.run(picked, c),
            })),
          }] : []),
        ]} />
      </>}
      <Button size="small" type="text" disabled={busy} onClick={clear}>Clear selection</Button>
    </div>
  );
}
