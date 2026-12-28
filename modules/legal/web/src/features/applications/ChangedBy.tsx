import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Modal, Select } from "antd";
import { useId, useState } from "react";
import { updateOrderTerm } from "./api";
import type { Requirement } from "./requirementTypes";
import { CHANGE_OPTIONS, orderAndPlace, titleOf } from "./requirementWords";

/** Changed by a later order: which one, and what it did. The earlier words, date and page stay as they were. */
export function ChangedBy({ code, requirement: r, all, onClose, onSaved }: {
  code: string; requirement: Requirement; all: Requirement[]; onClose: () => void; onSaved: () => Promise<void> | void;
}) {
  const id = useId();
  const [later, setLater] = useState<number | null>(r.changed_by);
  const [how, setHow] = useState(CHANGE_OPTIONS.some((o) => o.value === r.status) ? String(r.status) : "replaced");
  const save = useMutation({
    mutationFn: async (body: { changed_by_id: number | null; status: string }) => {
      await updateOrderTerm(code, r.application?.id ?? null, r.id, body);
      await onSaved();
    },
    onSuccess: onClose,
  });
  return (
    <Modal open title="Changed by a later order" onCancel={onClose}
      footer={
        <div className="req-foot">
          {r.changed_by && (
            <Button danger type="text" loading={save.isPending} onClick={() => save.mutate({ changed_by_id: null, status: "active" })}>
              It was not changed
            </Button>
          )}
          <Button type="text" onClick={onClose}>Cancel</Button>
          <Button type="primary" disabled={!later} loading={save.isPending} onClick={() => save.mutate({ changed_by_id: later, status: how })}>Save</Button>
        </div>
      }>
      <div className="req-form">
        <p className="req-lead">{titleOf(r)}</p>
        <div className="due-field">
          <label htmlFor={`${id}-later`}>What the later order requires</label>
          <Select id={`${id}-later`} showSearch optionFilterProp="label" placeholder="Choose the later requirement…" value={later ?? undefined}
            onChange={setLater} notFoundContent="Add what the later order requires first."
            options={all.filter((x) => x.id !== r.id).map((x) => ({ value: x.id, label: `${titleOf(x)} (${orderAndPlace(x)})` }))} />
        </div>
        <div className="due-field">
          <label htmlFor={`${id}-how`}>What it did</label>
          <Select id={`${id}-how`} value={how} onChange={setHow} options={CHANGE_OPTIONS} />
        </div>
        <p className="req-hint">This one is kept as it was recorded. It stops counting as open or overdue.</p>
        {save.error && <Alert type="error" showIcon role="alert" title={save.error.message} />}
      </div>
    </Modal>
  );
}
