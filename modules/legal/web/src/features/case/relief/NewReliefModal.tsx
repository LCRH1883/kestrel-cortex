import { useMutation } from "@tanstack/react-query";
import { Alert, Form, Modal } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { reliefApi } from "./api";
import { ReliefForm, reliefBody, type ReliefValues } from "./ReliefForm";

/** Add a relief item; `claims` pre-links it (e.g. from a claim's Relief tab). */
export function NewReliefModal({
  code,
  open,
  claims = [],
  onClose,
  onAdded,
}: {
  code: string;
  open: boolean;
  claims?: string[];
  onClose: () => void;
  onAdded: (id: string) => void;
}) {
  const [form] = Form.useForm<ReliefValues>();
  const [error, setError] = useState<string | null>(null);
  const preset = claims.join(",");
  useEffect(() => {
    if (!open) return;
    setError(null);
    form.resetFields();
    form.setFieldsValue({ kind: "general_damages", currency: "CAD", claims: preset ? preset.split(",") : [] });
  }, [open, form, preset]);
  const add = useMutation({
    mutationFn: (v: ReliefValues) => reliefApi.create(code, reliefBody(v)),
    onSuccess: (r) => {
      onAdded(r.local_id);
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not add."),
  });
  return (
    <Modal open={open} title="New relief" okText="Add" onOk={() => form.submit()} onCancel={onClose} confirmLoading={add.isPending} destroyOnHidden width={560}>
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <ReliefForm code={code} form={form} formName="relief-add" onFinish={(v) => add.mutate(v)} />
    </Modal>
  );
}
