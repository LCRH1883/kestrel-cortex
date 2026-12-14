import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Modal, Typography } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";

/**
 * Start a case with only a label. Court, court file number, title, code and parties are
 * added later on the Case page.
 */
export function StartCaseModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [form] = Form.useForm<{ label: string }>();
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => {
    if (open) {
      form.resetFields();
      setError(null);
    }
  }, [open, form]);

  const start = useMutation({
    mutationFn: (label: string) =>
      api<Proceeding>("proceedings", { method: "POST", body: JSON.stringify({ label }) }),
    onSuccess: async (created) => {
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      onClose();
      navigate(`/c/${created.code}/case`);
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not start the case."),
  });

  return (
    <Modal
      open={open}
      title="Start case"
      okText="Start"
      confirmLoading={start.isPending}
      onCancel={onClose}
      onOk={() => form.submit()}
      width={440}
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" onFinish={(v) => start.mutate(v.label.trim())}>
        <Form.Item
          name="label"
          label="Case label"
          rules={[
            { required: true, whitespace: true, message: "Give the case a name" },
            { max: 200, message: "Max 200 characters" },
          ]}
          extra="A name for you. Court details, parties and claims can be added later."
          style={{ marginBottom: 4 }}
        >
          <Input placeholder="Case name" autoFocus />
        </Form.Item>
      </Form>
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "12px 0 0" }}>
        Next you can add evidence to build toward your own pleading, or add a pleading you filed or were
        served with.
      </Typography.Paragraph>
    </Modal>
  );
}
