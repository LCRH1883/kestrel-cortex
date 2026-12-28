import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Input, Modal } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { newRequestId } from "./importQueue";

/** "Add physical item": an evidence label for an original with no file (a signed contract in the safe, a USB stick). */
export function AddPhysicalItem({ code }: { code: string }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [from, setFrom] = useState("");
  const [description, setDescription] = useState("");
  // One id per attempt: a retry after a lost answer never adds a second item.
  const [requestId, setRequestId] = useState(newRequestId);
  const add = useMutation({
    mutationFn: () => api<{ label: string }>(`proceedings/${encodeURIComponent(code)}/evidence-placeholders`, {
      method: "POST",
      body: JSON.stringify({ title: title.trim(), received_from: from.trim(), description: description.trim(), request_id: requestId }),
    }),
    onSuccess: ({ label }) => {
      message.success(`Added ${label}, a physical item with no file.`);
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      setOpen(false);
      setTitle(""); setFrom(""); setDescription(""); setRequestId(newRequestId());
      navigate(evidenceUrl(code, label));
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <>
      <Button onClick={() => setOpen(true)}>Add physical item</Button>
      <Modal open={open} title="Add a physical item" destroyOnHidden okText="Add item"
        okButtonProps={{ disabled: !title.trim(), loading: add.isPending }}
        onOk={() => add.mutate()} onCancel={() => !add.isPending && setOpen(false)}>
        <div className="form-rows">
          <label className="field-label" htmlFor="ph-title">Title</label>
          <Input id="ph-title" autoFocus maxLength={300} value={title} onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Signed original contract" />
          <label className="field-label" htmlFor="ph-from">Received from</label>
          <Input id="ph-from" maxLength={200} value={from} onChange={(e) => setFrom(e.target.value)} />
          <label className="field-label" htmlFor="ph-desc">Where it is kept</label>
          <Input.TextArea id="ph-desc" maxLength={2000} autoSize={{ minRows: 2 }} value={description}
            onChange={(e) => setDescription(e.target.value)} />
          <p className="note">
            The item gets an evidence number with no file. You can add a scan later with Replace file.
          </p>
        </div>
      </Modal>
    </>
  );
}
