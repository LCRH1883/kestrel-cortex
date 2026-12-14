import { BranchesOutlined, DownOutlined, LinkOutlined } from "@ant-design/icons";
import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Dropdown, Modal } from "antd";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { EvidenceRelationship, EvidenceRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ReviewSelection, SelectedFiles } from "./SelectionReview";
import { Relationship } from "./Relationship";
import { useChangeLink } from "./RelatedEvidence";
import { pickedEvidence, sharingOutcome } from "./evidenceList";
import { itemInLinkedKey, linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";

export type LinkedChoice = { code: string; name: string };

/**
 * "Also use in" for evidence: the cases linked to this one, and an action that approves one or more items for a
 * linked case (as they are approved here). Also keeps the rows ticked in the evidence list.
 */
export function useAlsoUseIn(code: string, rows: EvidenceRow[]) {
  const linked = useQuery({ queryKey: linkedCasesKey(code), queryFn: () => linkedCasesApi.list(code) });
  const choices: LinkedChoice[] = (linked.isSuccess ? linked.data : []).map((l) => ({
    code: l.case.code,
    name: l.case.label || l.case.title || l.case.code,
  }));
  const [labels, setPicked] = useState<string[]>([]);
  const selection = useMemo(() => pickedEvidence(rows, labels), [rows, labels]);
  const picked = useMemo(() => selection.picked.map((r) => r.label), [selection]);
  // Restored access should never silently reselect a file.
  useEffect(() => {
    if (picked.length !== labels.length) setPicked(picked);
  }, [labels, picked]);
  const pair = useChangeLink(code);
  // The toolbar remounts at the drawer breakpoint. Scope its choice to this exact ordered selection.
  const [pairChoice, setPairChoice] = useState<{ labels: string[]; relationship: EvidenceRelationship }>();
  const relationship: EvidenceRelationship = pairChoice?.labels === labels ? pairChoice.relationship : "related";
  const setRelationship = (value: EvidenceRelationship) => setPairChoice({ labels, relationship: value });
  const { busy, run } = useShareEvidence(code);

  const [review, setReview] = useState<{ labels: string[]; target: LinkedChoice }>();

  function share(labels: string[], target: LinkedChoice) {
    if (busy || pair.isPending) return;
    run({ labels, target }, {
      onSuccess: (res) => {
        setReview(undefined);
        const done = new Set([...res.used, ...res.already, ...res.missing]);
        setPicked((current) => current.filter((label) => !done.has(label)));
      },
    });
  }

  function requestShare(labels: string[], target: LinkedChoice) {
    if (labels.length > 1) setReview({ labels, target });
    else share(labels, target);
  }

  return { choices, picked, setPicked, busy: busy || pair.isPending, run: requestShare, review, setReview, share,
    code, selection, pair, relationship, setRelationship, sharing: busy };
}

/** All three entry points share one request and report the server's actual result. */
export function useShareEvidence(code: string) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const mutationKey = ["share-evidence", code];
  const busy = useIsMutating({ mutationKey }) > 0;
  const mutation = useMutation({
    mutationKey,
    mutationFn: ({ labels, target }: { labels: string[]; target: LinkedChoice }) =>
      linkedCasesApi.useIn(code, target.code, labels),
    onSuccess: async (res, { labels, target }) => {
      const { level, text } = sharingOutcome(res, target.name);
      const key = JSON.stringify(["share-evidence", code, target.code, ...[...labels].sort()]);
      message[level]({ key, content: text });
      await Promise.all([
        ...labels.map((label) => qc.invalidateQueries({ queryKey: itemInLinkedKey(code, label) })),
        qc.invalidateQueries({ queryKey: ["evidence", target.code] }),
        ...(res.missing.length ? [qc.invalidateQueries({ queryKey: ["evidence", code] })] : []),
      ]);
    },
    onError: (error) => {
      message.error(error.message);
      void qc.invalidateQueries({ queryKey: linkedCasesKey(code) });
      void qc.invalidateQueries({ queryKey: ["evidence-linked-cases", code] });
    },
  });
  return { busy, run: mutation.mutate };
}

function ConnectPair({ use, clear, detailsUrl }: { use: ReturnType<typeof useAlsoUseIn>; clear: () => void; detailsUrl: (id: string) => string }) {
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

/** Connecting two files in this case and granting access in another are separate actions. */
export function SelectionBar({ use, shown, choose, detailsUrl, linkGroup, children }: {
  use: ReturnType<typeof useAlsoUseIn>;
  shown: EvidenceRow[];
  choose: (label: string) => void;
  detailsUrl: (label: string) => string;
  linkGroup: (labels: string[]) => void;
  children?: ReactNode;
}) {
  const { picked, code, selection, busy, review } = use;
  if (!picked.length && !review) return null;
  const changed = review && (review.labels.length !== picked.length ||
    review.labels.some((id, index) => picked[index] !== id) ||
    !use.choices.some((c) => c.code === review.target.code));
  const visible = new Set(shown.map((r) => r.label));
  const files = { rows: selection.picked, code, visible, detailsUrl };
  const clear = () => use.setPicked([]);
  return (
    <div className="ev-selection" role="group" aria-label="Selected evidence">
      {review && (
        <Modal open title={`Also use ${review.labels.length} items in ${review.target.code}?`}
          okText={`Allow use in ${review.target.code}`} okButtonProps={{ disabled: changed || busy }}
          confirmLoading={use.sharing} cancelButtonProps={{ disabled: busy }} closable={!busy}
          onCancel={() => { if (!busy) use.setReview(undefined); }}
          onOk={() => { if (!changed) use.share(review.labels, review.target); }}>
          {changed ? <Alert type="warning" title="The selection or linked case changed. Cancel and review it again." /> :
            <>
              <p><strong>{review.target.name}</strong> will have access to these items.
                Evidence links and notes stay in {code}.</p>
              <SelectedFiles {...files} close={() => use.setReview(undefined)} />
            </>}
        </Modal>
      )}
      {!!picked.length && <ReviewSelection {...files} busy={busy}
        remove={(id) => use.setPicked((ids) => ids.filter((v) => v !== id))} />}
      {(picked.length === 1 || selection.linked) && selection.picked.map((row) => (
        <RefLink key={row.label} className="mono" to={detailsUrl(row.label)} title={row.title}>
          {row.label}
        </RefLink>
      ))}
      {picked.length === 1 && (
        <Button size="small" disabled={busy} icon={<LinkOutlined aria-hidden />} onClick={() => choose(picked[0])}>
          Link evidence…
        </Button>
      )}
      {picked.length === 2 && (selection.linked ? (
        <RefLink to={detailsUrl(picked[0])} onClick={() => use.setPicked([])}>Already linked · View link</RefLink>
      ) : (
        <ConnectPair use={use} clear={clear} detailsUrl={detailsUrl} />
      ))}
      {picked.length > 2 && (picked.length <= 100 ? (
        <Button size="small" type="primary" icon={<LinkOutlined aria-hidden />} disabled={busy}
          onClick={() => linkGroup(picked)}>Link selected…</Button>
      ) : <span className="muted">Select up to 100 files to link at once.</span>)}
      {children}
      {use.choices.length > 0 && (
        <Dropdown disabled={busy} trigger={["click"]} menu={{
          items: use.choices.map((c) => ({ key: c.code, label: `${c.code} · ${c.name}` })),
          onClick: ({ key }) => use.run(picked, use.choices.find((c) => c.code === key)!),
        }}>
          <Button size="small" icon={<BranchesOutlined aria-hidden />} loading={use.sharing}>
            Also use in <DownOutlined aria-hidden />
          </Button>
        </Dropdown>
      )}
      <Button size="small" type="text" disabled={busy} onClick={() => use.setPicked([])}>Clear selection</Button>
    </div>
  );
}
