import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal, Select } from "antd";
import { useEffect, useId, useState } from "react";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";

const INBOX = "inbox";

interface MoveResult {
  label: string;
  to: string;
  kept: { detail: string }[];
}

/**
 * "Move to another case…" / "Move to the Inbox…": the item leaves this case (its permissions here are revoked with
 * the reason, and logged). Moving to a case approves it there first. Nothing is deleted.
 */
export function MoveEvidenceModal({
  code,
  label,
  to,
  onClose,
  onRemoved,
}: {
  code: string;
  label: string | null;
  /** "case" to choose a case, or "inbox". */
  to: "case" | "inbox";
  onClose: () => void;
  onRemoved: (label: string) => void;
}) {
  const qc = useQueryClient();
  const { message, modal } = App.useApp();
  const fid = useId();
  const [target, setTarget] = useState<string | undefined>();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const proceedings = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
    enabled: !!label && to === "case",
  });

  useEffect(() => {
    setTarget(undefined);
    setReason("");
    setError(null);
  }, [label, to]);

  const cases = (proceedings.data ?? []).filter((p) => p.code !== code);
  const ready = !!reason.trim() && (to === "inbox" ||
    (proceedings.isSuccess && cases.some((p) => p.code === target)));
  async function submit() {
    if (!label || busy || !ready) return;
    const dest = to === "inbox" ? INBOX : target;
    if (!dest) {
      setError("Choose the case to move it to.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api<MoveResult>(
        `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label)}/move`,
        { method: "POST", body: JSON.stringify({ to: dest, reason }) },
      );
      onRemoved(label);
      void qc.invalidateQueries({ queryKey: ["inbox"] });
      const head = res.to === INBOX ? `${label} is back in the Evidence Inbox.` : `${label} moved to ${res.to}.`;
      if (res.kept.length)
        modal.info({
          title: head,
          content: (
            <div>
              <p>These records in {code} already used it and keep it as it was:</p>
              <ul>
                {res.kept.map((k, i) => (
                  <li key={i}>{k.detail}</li>
                ))}
              </ul>
            </div>
          ),
        });
      else message.success(head);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Couldn't move it.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={!!label}
      title={to === "inbox" ? `Move ${label} to the Inbox` : `Move ${label} to another case`}
      okText="Move"
      okButtonProps={{ disabled: !ready }}
      confirmLoading={busy}
      onOk={submit}
      onCancel={() => { if (!busy) onClose(); }}
      cancelButtonProps={{ disabled: busy }}
      closable={!busy}
      destroyOnHidden
    >
      <p className="muted" style={{ marginTop: 0 }}>
        {to === "inbox"
          ? `It leaves ${code} and waits in the Evidence Inbox to be sorted again.`
          : `It leaves ${code} and is used in the case you choose.`}{" "}
        Evidence links stay in {code} and are hidden while the item is away.
        Filed documents, binder editions and exhibits keep their copies.
      </p>
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      {to === "case" && (
        <div style={{ marginBottom: 12 }}>
          <label htmlFor={`${fid}-case`} style={{ display: "block", marginBottom: 4 }}>
            Case
          </label>
          {proceedings.isError && <Alert type="error" title="Couldn’t load cases" action={
            <Button size="small" onClick={() => void proceedings.refetch()}>Retry</Button>
          } />}
          {proceedings.isSuccess && !cases.length && <p>No other case is available.</p>}
          <Select
            loading={proceedings.isFetching}
            disabled={busy || !cases.length || proceedings.isError}
            id={`${fid}-case`}
            style={{ width: "100%" }}
            showSearch
            value={target}
            onChange={setTarget}
            placeholder="Choose a case"
            optionFilterProp="label"
            options={cases
              .map((p) => ({ value: p.code, label: `${p.code} · ${p.label || p.title}` }))}
          />
        </div>
      )}
      <label htmlFor={`${fid}-reason`} style={{ display: "block", marginBottom: 4 }}>
        Reason (kept with the change)
      </label>
      <Input.TextArea
        id={`${fid}-reason`}
        autoSize={{ minRows: 2, maxRows: 4 }}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder={to === "inbox" ? "Reason for returning to the inbox" : "Reason for moving this evidence"}
      />
    </Modal>
  );
}
