import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Input, Modal, Select } from "antd";
import { useId, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { updateOrderTerm } from "./api";
import type { Requirement } from "./requirementTypes";
import { doneStatus, titleOf } from "./requirementWords";

/** Mark as done: the day it was done and the document that shows it. Both may stay empty; nothing is checked for you. */
export function MarkDone({ code, requirement: r, today, onClose, onSaved }: {
  code: string; requirement: Requirement; today: string; onClose: () => void; onSaved: () => Promise<void> | void;
}) {
  const id = useId();
  const [day, setDay] = useState(r.done_on ?? "");
  const [proof, setProof] = useState<number | null>(r.proof?.family_id ?? null);
  const docs = useQuery({
    queryKey: ["register-options", code],
    queryFn: () => api<{ items: { id: number; display_label: string; official_title?: string }[] }>(`proceedings/${encodeURIComponent(code)}/documents`),
  });
  const save = useMutation({
    mutationFn: async () => {
      await updateOrderTerm(code, r.application?.id ?? null, r.id, { status: doneStatus(r), done_on: day || null, compliance_family_id: proof });
      await onSaved();
    },
    onSuccess: onClose,
  });
  return (
    <Modal open title="Mark as done" okText="Mark as done" confirmLoading={save.isPending} onOk={() => save.mutate()} onCancel={onClose}>
      <div className="req-form">
        <p className="req-lead">{titleOf(r)}</p>
        <div className="due-field req-day">
          <label htmlFor={`${id}-day`}>Day it was done</label>
          <Input id={`${id}-day`} type="date" max={today} value={day} onChange={(e) => setDay(e.target.value)} />
        </div>
        <div className="due-field">
          <label htmlFor={`${id}-proof`}>Document that shows it (optional)</label>
          <Select id={`${id}-proof`} allowClear showSearch optionFilterProp="label" loading={docs.isPending} placeholder="Choose a court document…"
            value={proof ?? undefined} onChange={(v?: number) => setProof(v ?? null)}
            options={(docs.data?.items ?? []).map((d) => ({ value: d.id, label: d.display_label || d.official_title || `Document #${d.id}` }))} />
          {docs.isError && <span role="alert">The case's documents could not be listed.</span>}
        </div>
        {save.error && <Alert type="error" showIcon role="alert" title={save.error.message} />}
      </div>
    </Modal>
  );
}
