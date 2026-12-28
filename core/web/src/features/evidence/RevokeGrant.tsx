import { useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Modal } from "antd";
import { useId, useState } from "react";
import { api, ApiError, type GrantChange, type GrantRevokeResult } from "@caseorg/api-client/api";
import { resetChatAccess } from "../chats/cache";
import { shortDate } from "./kinds";

/** The latest logged change of a grant, as one muted line: "Revoked 8 Dec 2026: reason". */
export function GrantChangeLine({ change }: { change: GrantChange | null }) {
  if (!change) return null;
  const what = change.to_status === "revoked" ? "Revoked" : change.from_status === "revoked" ? "Approved again" : "Approved";
  return (
    <div className="note">
      {what} <span className="num">{shortDate(change.changed_at)}</span>: {change.reason}
    </div>
  );
}

/** "Revoke use in this case…": asks for a reason and says what stops working before it withdraws the grant. */
export function RevokeGrantButton({ code, label, grantId, onRemoved }: {
  code: string; label: string; grantId: number; onRemoved: (label: string) => void;
}) {
  const reasonId = useId();
  const qc = useQueryClient();
  const { message, modal } = App.useApp();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  async function revoke() {
    if (busy || !reason.trim()) return;
    setBusy(true);
    try {
      const res = await api<GrantRevokeResult>(`proceedings/${code}/grants/${grantId}/revoke`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setOpen(false);
      setReason("");
      void resetChatAccess(qc, code);
      void qc.resetQueries({ queryKey: ["attachment-repair", code] });
      void qc.invalidateQueries({ queryKey: ["evidence-linked-cases"], refetchType: "none" });
      if (res.still_in_case) {
        // The case may retain the item through a different copy or an earlier version.
        void qc.invalidateQueries({ queryKey: ["uses", code, label] });
        void qc.invalidateQueries({ queryKey: ["evidence", code] });
      } else {
        // Leave this panel before fetching again. It no longer has permission to read the item.
        onRemoved(label);
      }
      const head = res.still_in_case
        ? `This copy is no longer used in ${code}. ${label} stays in ${code} through another permission.`
        : `${label} is no longer used in ${code}.`;
      if (res.kept.length) {
        modal.info({
          title: head,
          content: (
            <div>
              <p>These records already used it and stay as they are:</p>
              <ul>
                {res.kept.map((k, i) => (
                  <li key={i}>{k.detail}</li>
                ))}
              </ul>
            </div>
          ),
        });
      } else message.success(head);
    } catch (err) {
      message.error(err instanceof ApiError ? err.message : "Couldn't revoke it.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button type="link" size="small" danger style={{ padding: 0 }} onClick={() => setOpen(true)}>
        Revoke use in this case…
      </Button>
      <Modal
        open={open}
        title={`Revoke use of ${label} in ${code}?`}
        okText="Revoke use"
        okButtonProps={{ danger: true, disabled: !reason.trim(), loading: busy }}
        onOk={() => void revoke()}
        onCancel={() => { if (!busy) { setOpen(false); setReason(""); } }}
        cancelButtonProps={{ disabled: busy }}
        closable={!busy}
      >
        <p>If this is the last permission for {label} in {code}, the item and its links will be hidden in this case.</p>
        <ul>
          <li>Search and AI tools in this case will lose access to this copy.</li>
          <li>Exhibit copies made from it in this case warn that a source was taken out of the case.</li>
          <li>
            Frozen binder editions, court exhibits and filed documents keep the copies they already used.
          </li>
        </ul>
        <label htmlFor={reasonId}>Reason (kept with the change)</label>
        <Input.TextArea
          id={reasonId}
          disabled={busy}
          rows={3}
          value={reason}
          maxLength={2000}
          onChange={(e) => setReason(e.target.value)}
          placeholder="Source and applicable restrictions"
        />
      </Modal>
    </>
  );
}
