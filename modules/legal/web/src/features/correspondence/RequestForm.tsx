import { Alert, Form, Input, Modal, Radio } from "antd";
import { useEffect } from "react";
import type { RequestValues } from "./requestsApi";
import { whoAsks, type RequestRow } from "./requestWords";

/** What is asked, who asks, who has to answer and by when: for a letter written here and for an email. */
export function RequestForm({ open, title, request, start, note, pending, error, onSave, onClose }: {
  open: boolean;
  title: string;
  /** The request being changed. */
  request?: RequestRow;
  /** What a new one starts with; read when the form opens. */
  start?: Partial<RequestValues>;
  note?: string;
  pending: boolean;
  error?: Error | null;
  /** `done` closes the form once it is saved. */
  onSave: (values: RequestValues, done: () => void) => void;
  onClose: () => void;
}) {
  const [form] = Form.useForm<RequestValues>();
  const deadline = Form.useWatch("deadline", form);
  useEffect(() => {
    if (!open) return;
    form.resetFields();
    form.setFieldsValue(request ? {
      subject: request.subject, asked_by: whoAsks(request) || undefined, responsible_party: request.responsible_party,
      asked_on: request.asked_on, deadline: request.deadline ?? "", deadline_source: request.deadline_source,
    } : start ?? {});
  }, [open, request?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Modal title={title} open={open} onCancel={onClose} okText="Save request" confirmLoading={pending} onOk={() => form.submit()} forceRender>
      {error && <Alert type="error" showIcon title={error.message} />}
      {note && <p className="letter-note">{note}</p>}
      <Form form={form} layout="vertical" requiredMark={false} onFinish={(values) => onSave(values, onClose)}>
        <Form.Item name="subject" label="What is asked" rules={[{ required: true, whitespace: true, message: "Say what is asked for" }]}>
          <Input.TextArea maxLength={300} autoSize={{ minRows: 1, maxRows: 4 }} />
        </Form.Item>
        <Form.Item name="asked_by" label="Who asks" rules={[{ required: true, message: "Choose who asks" }]}>
          <Radio.Group options={[{ value: "you", label: "You" }, { value: "them", label: "Them" }]} />
        </Form.Item>
        <Form.Item name="responsible_party" label="Who has to answer" rules={[{ required: true, whitespace: true, message: "Say who has to answer" }]}>
          <Input maxLength={240} />
        </Form.Item>
        <Form.Item name="asked_on" label="Asked on" rules={[{ required: true, message: "Choose the date" }]}><Input type="date" /></Form.Item>
        <Form.Item name="deadline" label="Reply by (optional)"><Input type="date" /></Form.Item>
        <Form.Item name="deadline_source" label="Where that date comes from" extra="Needed with a date, e.g. the letter's own words."
          dependencies={["deadline"]} rules={[{ required: !!deadline, whitespace: true, message: "Say where the date comes from" }]}>
          <Input maxLength={300} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
