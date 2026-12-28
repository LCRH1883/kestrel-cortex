import { WarningOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Modal, Spin } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { CitationReviewItem } from "./CitationReviewItem";
import type { ReviewChoice, ReviewCitationList } from "./ocrCitationTypes";

interface Props {
  code: string;
  label: string;
  version: number;
  pageCount: number | null;
  open: boolean;
  setOpen: (open: boolean) => void;
}

/** While the app is still following certain matches in the background, look again this often. */
const SETTLING_MS = 4000;
const SETTLING_CHECKS = 15;

export const ocrCitationReviewKey = (code: string, label: string, version: number) =>
  ["ocr-citation-review", code, label, version];

export function OcrCitationReview({ code, label, version, pageCount, open, setOpen }: Props) {
  const cache = useQueryClient();
  const endpoint = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/versions/${version}`;
  const reviewEndpoint = `${endpoint}/ocr-citation-review`;
  const baseQueryKey = ocrCitationReviewKey(code, label, version);
  const [showReviewed, setShowReviewed] = useState(false);
  const list = useQuery({
    queryKey: showReviewed ? [...baseQueryKey, "all"] : baseQueryKey,
    queryFn: ({ signal }) =>
      api<ReviewCitationList>(showReviewed ? `${reviewEndpoint}?include_reviewed=1` : reviewEndpoint, {
        signal,
        cache: "no-store",
      }),
    refetchOnWindowFocus: "always",
    refetchInterval: (query) =>
      query.state.dataUpdateCount < SETTLING_CHECKS
        && query.state.data?.items.some((item) => !item.reviewed && item.status === "exact_match") ? SETTLING_MS : false,
    retry: false,
  });
  const decision = useMutation({
    mutationFn: ({ anchorId, runId, choice }: { anchorId: number; runId: number; choice: ReviewChoice }) =>
      api(`${reviewEndpoint}/${anchorId}`, {
        method: "POST",
        body: JSON.stringify({ ...choice, run_id: runId }),
      }),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: baseQueryKey }),
        // Without a version: a passage of an earlier version may have moved to this one.
        cache.invalidateQueries({ queryKey: ["uses", code, label] }),
        cache.invalidateQueries({ queryKey: ["comments", code, label] }),
        cache.invalidateQueries({ queryKey: ["anchor", code] }),
        cache.invalidateQueries({ queryKey: ["evidence", code] }),
        cache.invalidateQueries({ queryKey: ["events", code] }),
      ]);
    },
  });
  const run = list.data?.current_run;
  const pending = list.data?.pending_count ?? 0;
  const items = list.data?.items ?? [];
  const reviewedCount = Math.max(0, (list.data?.total_count ?? pending) - pending);
  const expected = showReviewed ? list.data?.total_count ?? 0 : pending;
  const error = decision.error ?? list.error;
  // A background refresh must not take the buttons away while someone is choosing.
  const disabled = list.isPending || list.isError || decision.isPending;
  function close() {
    setShowReviewed(false);
    decision.reset();
    setOpen(false);
  }
  return <>
    {(pending > 0 || list.isError) && <div className="rd-notice" role="status">
      <WarningOutlined aria-hidden />
      <span>{pending > 0
        ? `This document was read again. ${pending === 1 ? "1 citation needs" : `${pending} citations need`} a check.`
        : "Could not check the citations of this document."}</span>
      <Button size="small" onClick={() => {
        void list.refetch();
        setOpen(true);
      }}>Review citations{pending > 0 ? ` (${pending})` : ""}</Button>
    </div>}
    {open && <Modal open title="Review citations" width={860} onCancel={close}
      closable={!decision.isPending} keyboard={!decision.isPending} mask={{ closable: false }}
      footer={<Button disabled={decision.isPending} onClick={close}>Close</Button>}>
      {error && <Alert type="error" title={error.message} action={<Button size="small" onClick={() => {
        decision.reset();
        void list.refetch();
      }}>Refresh</Button>} />}
      {list.isPending && <Spin aria-label="Loading citations" />}
      {pending > 0 && <p>
        This document’s text was read again. These passages still point to the text they were made from, and stay
        there until you choose.
      </p>}
      {(reviewedCount > 0 || showReviewed) && <div className="reader-citation-controls">
        <Checkbox checked={showReviewed} disabled={decision.isPending} onChange={(e) => setShowReviewed(e.target.checked)}>
          Show reviewed{reviewedCount > 0 ? ` (${reviewedCount})` : ""}
        </Checkbox>
      </div>}
      {list.isSuccess && pending === 0 && <p role="status">No citations need review for this reading.</p>}
      {run && items.map((item, index) => <CitationReviewItem key={`${run.id}:${item.anchor_id}`} code={code} label={label}
        version={version} versionKind={list.data!.version.kind} run={run} pageCount={pageCount} item={item}
        disabled={disabled} startOpen={index === 0 && !item.reviewed}
        decide={(choice) => decision.mutate({ anchorId: item.anchor_id, runId: run.id, choice })}
        reload={() => void list.refetch()} />)}
      {expected > items.length && <p className="reader-citation-meta">
        Showing the first {items.length} of {expected}. More appear as you decide.
      </p>}
    </Modal>}
  </>;
}
