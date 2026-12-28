import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";

type RepairStatus = "eligible" | "already_correct" | "ambiguous" | "contradictory" | "unavailable" | "reference_only";
type Candidate = { parent_receipt_id: number; locator: string; reason: string; status: RepairStatus };
type Sources = { parent_version?: number; family_occurrence?: number | null };
type Correction = {
  id: string;
  parent_receipt_id: number;
  locator: string;
  child_label: string;
  child_version: number;
  at: string;
  actor_label: string;
  reason: string;
  current: boolean;
  sources?: Sources;
};
type Preview = Candidate & {
  token?: string;
  association?: { child_label: string; child_version: number };
  sources?: Sources;
};
type Applied = { status: "applied" | "already_applied"; correction_id: string };

function post<T>(path: string, body: object) {
  return api<T>(path, { method: "POST", body: JSON.stringify(body) });
}

export function AttachmentRepair({ code, label, receipt }: { code: string; label: string; receipt: number }) {
  const path = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/attachment-repair`;
  const candidates = useQuery({
    queryKey: ["attachment-repair", code, label],
    queryFn: () => api<{ candidates: Candidate[]; corrections?: Correction[] }>(path),
    retry: false,
    refetchOnMount: "always",
  });
  if (candidates.isError) {
    if (candidates.error instanceof ApiError && [403, 404].includes(candidates.error.status)) return null;
    return <Alert type="error" title="Could not check for attachment corrections."
      action={<Button size="small" onClick={() => void candidates.refetch()}>Retry</Button>} />;
  }
  if (!candidates.isFetchedAfterMount || !candidates.data) return null;
  const current = candidates.data;
  return <>
    {current.corrections?.filter(row => row.parent_receipt_id === receipt).map(row => (
      <div key={row.id}>
        <div>
          <time dateTime={row.at}>{formatDateTime(row.at)}</time> ·{" "}
          {row.current ? "Current attachment correction" : "Superseded attachment correction"}
          {row.actor_label && ` · ${row.actor_label}`}
        </div>
        <div>
          Part {row.locator} · <RefLink to={readerUrl(code, row.child_label, row.child_version, null)}>
            {row.child_label} v{row.child_version}
          </RefLink>
        </div>
        <div>Reason · {row.reason}</div>
        <RepairSources code={code} label={label} locator={row.locator} sources={row.sources} />
        <div>Decision {row.id}</div>
      </div>
    ))}
    {current.candidates.filter(row => row.parent_receipt_id === receipt).map(row => (
      row.status === "eligible"
        ? <RepairRow key={row.locator} code={code} label={label} path={path} candidate={row} />
        : <div key={row.locator}>Attachment part {row.locator} · {row.reason}</div>
    ))}
  </>;
}

function RepairSources({ code, label, locator, sources }: {
  code: string; label: string; locator: string; sources?: Sources;
}) {
  return <>
    {sources?.parent_version && (
      <div>
        Parsed source · <RefLink to={readerUrl(code, label, sources.parent_version, null)}>
          {label} v{sources.parent_version}
        </RefLink> · part {locator}
      </div>
    )}
    {sources?.family_occurrence != null && <div>Recorded occurrence {sources.family_occurrence}</div>}
  </>;
}

function RepairRow({ code, label, path, candidate }: { code: string; label: string; path: string; candidate: Candidate }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<Preview>();
  const [applied, setApplied] = useState<Applied>();
  const input = { parent_receipt_id: candidate.parent_receipt_id, locator: candidate.locator };
  const previewRequest = useMutation({
    mutationFn: () => post<Preview>(path, { action: "preview", ...input }),
    onSuccess: setPreview,
  });
  const applyRequest = useMutation({
    mutationFn: (token: string) => post<Applied>(path, { action: "apply", ...input, token, reason: reason.trim() }),
    onSuccess: result => {
      setPreview(undefined);
      setApplied(result);
      void qc.invalidateQueries({ queryKey: ["evidence", code, label] });
      void qc.invalidateQueries({ queryKey: ["attachment-repair", code, label] });
    },
    onError: error => {
      if (error instanceof ApiError && [400, 403, 404, 409, 410].includes(error.status)) setPreview(undefined);
    },
  });
  const pending = previewRequest.isPending || applyRequest.isPending;
  const error = applyRequest.error ?? previewRequest.error;
  if (applied) return <Alert type="success" title={`Attachment correction recorded · Decision ${applied.correction_id}`} />;
  return (
    <div>
      <div>Attachment part {candidate.locator} · {candidate.reason}</div>
      <Button size="small" loading={previewRequest.isPending} disabled={pending}
        onClick={() => {
          applyRequest.reset();
          setPreview(undefined);
          setReason("");
          previewRequest.mutate();
        }}>
        {preview ? "Refresh attachment correction preview" : "Preview attachment correction"}
      </Button>
      {preview && (
        <div>
          <div role="status">{preview.reason}</div>
          {preview.association && (
            <div>
              Proposed attachment · <RefLink to={readerUrl(code, preview.association.child_label, preview.association.child_version, null)}>
                {preview.association.child_label} v{preview.association.child_version}
              </RefLink>
            </div>
          )}
          <RepairSources code={code} label={label} locator={candidate.locator} sources={preview.sources} />
          {preview.status === "eligible" && preview.token && (
            <form onSubmit={event => {
              event.preventDefault();
              if (preview.token && reason.trim() && !pending) applyRequest.mutate(preview.token);
            }}>
              <label>
                Correction reason
                <Input.TextArea maxLength={2000} value={reason} onChange={event => setReason(event.target.value)} disabled={pending} />
              </label>
              <Button size="small" htmlType="submit" loading={applyRequest.isPending} disabled={!reason.trim() || pending}>
                Apply attachment correction
              </Button>
            </form>
          )}
        </div>
      )}
      {error && <Alert type="error" title={error instanceof ApiError && [409, 410].includes(error.status)
        ? "The preview is stale. Preview the correction again."
        : error.message} />}
    </div>
  );
}
