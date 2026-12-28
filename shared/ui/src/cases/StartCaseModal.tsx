import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Form, Input, Modal } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";
import { CourtIcon, FileTextOutlined, FolderOpenOutlined } from "../icons";
import "./startCase.css";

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
      title="Start a case"
      okText="Start case"
      confirmLoading={start.isPending}
      onCancel={onClose}
      onOk={() => form.submit()}
      width={440}
      destroyOnHidden
    >
      {error && <Alert type="error" showIcon title={error} />}
      <Form form={form} layout="vertical" requiredMark={false} className="start-form" onFinish={(v) => start.mutate(v.label.trim())}>
        <Form.Item
          name="label"
          label="Case label"
          rules={[
            { required: true, whitespace: true, message: "Give the case a name" },
            { max: 200, message: "Max 200 characters" },
          ]}
          extra="A name for you. It is the only thing needed now."
        >
          <Input placeholder="Case name" autoFocus />
        </Form.Item>
      </Form>
      <h3 className="start-title">What comes next</h3>
      <ul className="start-next">
        <li><FolderOpenOutlined aria-hidden /><span><strong>Add evidence</strong><span className="muted">Build toward your own pleading.</span></span></li>
        <li><FileTextOutlined aria-hidden /><span><strong>Or add a pleading</strong><span className="muted">One you filed or were served with.</span></span></li>
        <li><CourtIcon aria-hidden /><span><strong>Court details, parties and claims</strong><span className="muted">Add them when you have them.</span></span></li>
      </ul>
    </Modal>
  );
}
