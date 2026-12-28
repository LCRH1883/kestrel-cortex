import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useEffect, useMemo, useState } from "react";
import { api, type EvidenceRelationship, type EvidenceRow, type Proceeding } from "@caseorg/api-client/api";
import { useChangeLink } from "./RelatedEvidence";
import { pickedEvidence, sharingOutcome } from "./evidenceList";
import { itemCopiesKey, itemInLinkedKey, linkedCasesApi, linkedCasesKey } from "@caseorg/api-client/linkedCases";

export type LinkedChoice = { code: string; name: string; linked?: boolean };

/**
 * "Send copy to" for evidence: linked cases first, then all other active cases. Sending creates an
 * independent copy of each item inside the target case's own vault storage with its own item number.
 */
export function useAlsoUseIn(code: string, rows: EvidenceRow[]) {
  const linked = useQuery({ queryKey: linkedCasesKey(code), queryFn: () => linkedCasesApi.list(code) });
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const choices: LinkedChoice[] = useMemo(() => {
    const out: LinkedChoice[] = [];
    const seen = new Set<string>([code]);
    for (const l of linked.isSuccess ? linked.data : []) {
      if (seen.has(l.case.code)) continue;
      seen.add(l.case.code);
      out.push({ code: l.case.code, name: l.case.label || l.case.title || l.case.code, linked: true });
    }
    for (const p of proceedings.isSuccess ? proceedings.data : []) {
      if (seen.has(p.code)) continue;
      seen.add(p.code);
      out.push({ code: p.code, name: p.label || p.title || p.code, linked: false });
    }
    return out;
  }, [code, linked.isSuccess, linked.data, proceedings.isSuccess, proceedings.data]);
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

/** All entry points copy evidence into the destination case's separate vault and report the server's result. */
export function useShareEvidence(code: string) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const mutationKey = ["share-evidence", code];
  const busy = useIsMutating({ mutationKey }) > 0;
  const mutation = useMutation({
    mutationKey,
    mutationFn: ({ labels, target }: { labels: string[]; target: LinkedChoice }) =>
      linkedCasesApi.sendToCase(code, target.code, labels),
    onSuccess: async (res, { labels, target }) => {
      const { level, text } = sharingOutcome(res, target.name);
      const key = JSON.stringify(["share-evidence", code, target.code, ...[...labels].sort()]);
      message[level]({ key, content: text });
      await Promise.all([
        ...labels.map((label) => qc.invalidateQueries({ queryKey: itemInLinkedKey(code, label) })),
        ...labels.map((label) => qc.invalidateQueries({ queryKey: itemCopiesKey(code, label) })),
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
