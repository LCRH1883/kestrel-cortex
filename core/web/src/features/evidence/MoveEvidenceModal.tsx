import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Input, Modal } from "antd";
import { useEffect, useId, useState } from "react";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { CaseChoiceList } from "@caseorg/ui/cases/CaseChoiceList";

const INBOX = "inbox";

interface MovePreview {
  source: string;
  destination: string;
  receipts: number;
  parts: number;
  origin_here: number;
  origin_elsewhere: number;
  conditions: number;
  kept: { detail: string }[];
  preview: string;
}

interface MoveResult {
  label: string;
  new_label?: string;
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
  }, [code, label, to]);

  const cases = (proceedings.data ?? []).filter((p) => p.code !== code);
  const dest = to === "inbox" ? INBOX : target;
  const path = `proceedings/${encodeURIComponent(code)}/evidence/${encodeURIComponent(label ?? "")}/move`;
  const preview = useQuery({
    queryKey: ["move-preview", code, label, dest],
    queryFn: () => api<MovePreview>(`${path}?to=${encodeURIComponent(dest ?? "")}`),
    enabled: !!label && !!dest,
    gcTime: 0, staleTime: 0, retry: false, refetchOnWindowFocus: "always",
  });
  const plan = preview.isSuccess && !preview.isFetching ? preview.data : undefined;
  const ready = !!plan && plan.source === code && plan.destination === dest && !!reason.trim() && (to === "inbox" ||
    (proceedings.isSuccess && cases.some((p) => p.code === target)));
  async function submit() {
    if (!label || busy || !ready || !plan) return;
    if (!dest) {
      setError("Choose the case to move it to.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api<MoveResult>(
        path,
        { method: "POST", body: JSON.stringify({ to: dest, reason, preview: plan.preview }) },
      );
      onRemoved(label);
      void qc.invalidateQueries({ queryKey: ["inbox"] });
      const head = res.to === INBOX
        ? `${label} is back in the Evidence Inbox.`
        : res.new_label
          ? `${label} moved to ${res.to} as ${res.new_label}.`
          : `${label} moved to ${res.to}.`;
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
      void preview.refetch();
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
          : `An independent copy is placed in the destination case’s storage with its own item number, and access in ${code} is removed.`}{" "}
        Evidence links stay in {code} and are hidden while the item is away.
        Filed documents, binder editions and exhibits keep their copies.
      </p>
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      {to === "case" && (
        <div style={{ marginBottom: 12 }}>
          {proceedings.isError && <Alert type="error" title="Couldn’t load cases" action={
            <Button size="small" onClick={() => void proceedings.refetch()}>Retry</Button>
          } />}
          {proceedings.isSuccess && (
            <CaseChoiceList
              label="Case"
              multiple={false}
              disabled={busy}
              value={target ? [target] : []}
              onChange={(v) => setTarget(v[0])}
              empty="No other case is available."
              options={cases.map((p) => ({ value: p.code, label: `${p.code} · ${p.label || p.title}`, text: `${p.code} ${p.label || p.title}` }))}
            />
          )}
        </div>
      )}
      {dest && preview.isFetching && <p role="status">Checking affected copies…</p>}
      {dest && preview.isError && <Alert type="error" title="Could not verify this move"
        description={preview.error.message}
        action={<Button onClick={() => void preview.refetch()}>Retry</Button>} />}
      {plan && <div role="status">
        <strong>{plan.source} → {plan.destination === INBOX ? "Inbox" : plan.destination}</strong>
        <p>{plan.receipts} received copies · {plan.parts} attached parts · {plan.kept.length} retained records</p>
        <p>Recorded origin · {plan.origin_here} here · {plan.origin_elsewhere} elsewhere · {plan.receipts - plan.origin_here - plan.origin_elsewhere} unknown</p>
        {!!plan.conditions && <Alert type="warning" title={`Check recorded conditions on ${plan.conditions} copies before moving.`} />}
        {!!plan.kept.length && <ul>{plan.kept.map((row, i) => <li key={i}>{row.detail}</li>)}</ul>}
      </div>}
      <label htmlFor={`${fid}-reason`} style={{ display: "block", marginBottom: 4 }}>
        Reason (kept with the change)
      </label>
      <Input.TextArea
        id={`${fid}-reason`}
        autoSize={{ minRows: 2, maxRows: 4 }}
        disabled={busy}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        placeholder={to === "inbox" ? "Reason for returning to the inbox" : "Reason for moving this evidence"}
      />
    </Modal>
  );
}
