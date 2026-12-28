import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Modal, Select, Space } from "antd";
import { fileUrl } from "@caseorg/api-client/api";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { productionApi, productionKeys } from "./api";
import { itemStatusLines, redactionCandidates } from "./words";
import type { VersionStatus } from "./types";
import { RedactedCopyModal } from "./RedactedCopyModal";
import "./production.css";

/**
 * The evidence inspector's "Production" section (Details tab): the item's derived production status, as text, and
 * "Confirm redacted version" for items tagged "Needs redaction".
 */
export function EvidenceProductionSection({ code, label }: { code: string; label: string }) {
  const status = useQuery({ queryKey: productionKeys.item(code, label), queryFn: () => productionApi.itemStatus(code, label) });
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [reviewVersion, setReviewVersion] = useState<number>();
  function onCreate(version: number) {
    setCreating(false);
    setReviewVersion(version);
    setConfirming(true);
    void qc.invalidateQueries({ queryKey: productionKeys.item(code, label) });
    void qc.invalidateQueries({ queryKey: ["production-preflight", code] });
    void qc.invalidateQueries({ queryKey: ["evidence", code] });
  }
  if (status.isPending) return null;
  if (status.isError) {
    // Court documents and correspondence have no production status of their own.
    return null;
  }
  const lines = itemStatusLines(status.data);
  const candidates = redactionCandidates(status.data);
  const pdfSources = status.data.versions.filter((v) => v.redaction_source_pdf).map((v) => v.version);
  const confirmed = status.data.versions.filter((v) =>
    v.redaction_confirmed && (status.data.needs_redaction || v.generated_redaction));
  const canCreate = status.data.needs_redaction && pdfSources.length > 0;
  return (
    <PanelSection title="Production">
      <ul className="prd-ev-status">
        {lines.map((l) => <li key={l}>{l}</li>)}
      </ul>
      {(status.data.needs_redaction || candidates.length > 0 || confirmed.length > 0) && (
        <div className="prd-pad">
          {status.data.needs_redaction && (
            <p className="prd-problem">
              Tagged “Needs redaction”: only a redacted copy you have confirmed can be produced.
            </p>
          )}
          <Space wrap>
            {canCreate && (
              <Button size="small" onClick={() => setCreating(true)}>Create redacted PDF…</Button>
            )}
            {candidates.length > 0 && (
              <Button size="small" onClick={() => { setReviewVersion(undefined); setConfirming(true); }}>Confirm redacted version…</Button>
            )}
          </Space>
          {confirmed.map(({ version, generated_redaction, redaction_shareable }) => (
            <p key={version}>
              Version {version} is a confirmed redacted copy.{" "}
              {generated_redaction && !redaction_shareable ? (
                <Button size="small" onClick={() => { setReviewVersion(version); setConfirming(true); }}>
                  Authorize version {version} for sharing…
                </Button>
              ) : (
                <RefLink to={`/c/${encodeURIComponent(code)}/productions?add=${encodeURIComponent(label)}&add-version=${version}`}>
                  Add version {version} to production…
                </RefLink>
              )}
            </p>
          ))}
        </div>
      )}
      <p className="prd-pad"><RefLink to={`/c/${encodeURIComponent(code)}/productions?add=${encodeURIComponent(label)}`}>Add to production…</RefLink></p>
      {creating && canCreate && (
        <RedactedCopyModal code={code} label={label} versions={pdfSources}
          onClose={() => setCreating(false)} onCreate={onCreate} />
      )}
      {confirming && (reviewVersion !== undefined || candidates.length > 0) && (
        <ConfirmRedactionModal code={code} label={label} candidates={candidates}
          versions={status.data.versions} reviewVersion={reviewVersion}
          onClose={() => setConfirming(false)} />
      )}
    </PanelSection>
  );
}

function ConfirmRedactionModal({ code, label, candidates, versions, reviewVersion, onClose }: {
  code: string; label: string; candidates: number[]; versions: VersionStatus[];
  reviewVersion?: number; onClose: () => void;
}) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [version, setVersion] = useState(reviewVersion ?? candidates.at(-1)!);
  const [checked, setChecked] = useState(false);
  const [authorizeSharing, setAuthorizeSharing] = useState(false);
  const selected = versions.find((row) => row.version === version);
  const alreadyConfirmed = selected?.redaction_confirmed === true;
  const canRequestSharing = (selected?.generated_redaction ?? (reviewVersion !== undefined)) && !selected?.redaction_shareable;
  const confirm = useMutation({
    mutationFn: () => productionApi.confirmRedaction(code, label, version, canRequestSharing && authorizeSharing),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: productionKeys.item(code, label) });
      void qc.invalidateQueries({ queryKey: ["production-preflight", code] });
      message.success(authorizeSharing
        ? `Redacted version ${version} of ${label} is authorized for sharing in this case.`
        : `Version ${version} of ${label} is recorded as a redacted copy you checked.`);
      onClose();
    },
  });
  return (
    <Modal open title={alreadyConfirmed ? `Authorize redacted version ${version} for sharing` : `Confirm a redacted version of ${label}`}
      okText={alreadyConfirmed ? "Authorize sharing" : "Confirm"} onCancel={onClose} destroyOnHidden
      closable={!confirm.isPending} mask={{ closable: false }} keyboard={!confirm.isPending}
      cancelButtonProps={{ disabled: confirm.isPending }}
      okButtonProps={{ disabled: alreadyConfirmed ? !authorizeSharing : !checked, loading: confirm.isPending }}
      onOk={() => confirm.mutate()}>
      <p>{reviewVersion !== undefined
        ? `Open or download redacted version ${version} to review every page.`
        : "Choose the redacted version you created or uploaded, then open or download it to review every page."}
        {!alreadyConfirmed && " Confirmation can't be undone."}</p>
      {reviewVersion === undefined && (
        <>
          <label className="field-label" htmlFor="prd-redact-version">Version</label>
          <Select id="prd-redact-version" style={{ width: "100%" }} value={version} disabled={confirm.isPending}
            onChange={(next) => { setVersion(next); setChecked(false); setAuthorizeSharing(false); }}
            options={candidates.map((v) => ({ value: v, label: `Version ${v}` }))} />
        </>
      )}
      <Space wrap>
        <Button href={fileUrl(code, label, version)} target="_blank" rel="noreferrer">Open version {version}</Button>
        <Button href={`${fileUrl(code, label, version)}&download=1`} download>Download version {version}</Button>
      </Space>
      {!alreadyConfirmed && (
        <p><Checkbox disabled={confirm.isPending} checked={checked} onChange={(e) => setChecked(e.target.checked)}>
          I checked this redaction
        </Checkbox></p>
      )}
      {canRequestSharing && (
        <p><Checkbox disabled={confirm.isPending} checked={authorizeSharing} onChange={(e) => setAuthorizeSharing(e.target.checked)}>
          Authorize this redacted copy for sharing in this case
        </Checkbox></p>
      )}
      {confirm.isError && <Alert type="error" title={confirm.error.message} />}
    </Modal>
  );
}
