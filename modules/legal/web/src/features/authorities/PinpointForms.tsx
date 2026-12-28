import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, Radio, Select } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import "@caseorg/core-web/features/chronology/chronology.css";
import { attachPinpoint, type AuthorityDetail } from "./types";
import { NO_USE, UseFields, type UseValue } from "./UseFields";

export function NewPinpointForm({ code, authorityId, onDone }: { code: string; authorityId: number; onDone?: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) =>
      api(`proceedings/${code}/authorities/${authorityId}/pinpoints`, {
        method: "POST",
        body: JSON.stringify({ ...values, verified_on: values.verified_on || null }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["authority", code, authorityId] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      form.resetFields();
      message.success("Pinpoint added");
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Form form={form} layout="vertical" className="u5-form" initialValues={{ kind: "para" }} onFinish={(v) => save.mutate(v)}>
      <Form.Item name="kind" label="By">
        <Radio.Group aria-label="Pinpoint by" options={[{ value: "para", label: "Paragraph" }, { value: "page", label: "Page" }]} />
      </Form.Item>
      <div className="au-form-row">
        <Form.Item name="start" label="From" rules={[{ required: true, message: "Required" }]}>
          <Input className="au-w-year" />
        </Form.Item>
        <Form.Item name="end" label="To (optional)">
          <Input className="au-w-year" />
        </Form.Item>
      </div>
      <Form.Item name="verified_on" label="Checked against the text on">
        <Input type="date" className="au-w-date" />
      </Form.Item>
      <Form.Item
        name="proposition"
        label="What it stands for, in your own words"
        rules={[{ required: true, message: "State the proposition" }]}
      >
        <Input.TextArea rows={3} />
      </Form.Item>
      <Form.Item name="quote" label="Short quotation (optional)">
        <Input.TextArea rows={2} maxLength={1000} />
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          Add pinpoint
        </Button>
      </div>
    </Form>
  );
}

/** Cite one of the authority's pinpoints on an allegation or argument in this proceeding. */
export function CitePinpointForm({ code, authority, pinpointId, onPinpoint, onDone }: {
  code: string;
  authority: AuthorityDetail;
  pinpointId?: number;
  onPinpoint: (id: number | undefined) => void;
  onDone?: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [use, setUse] = useState<UseValue>(NO_USE);
  const { claim, argument, role, note } = use;
  const save = useMutation({
    mutationFn: () => attachPinpoint(code, pinpointId!, { role, note, ...(argument ? { argument_id: argument } : { claim }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["authority", code] });
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      message.success("Cited");
      setUse({ ...use, note: "" });
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });
  return (
    <Form layout="vertical" className="u5-form" onFinish={() => pinpointId && claim && save.mutate()}>
      <Form.Item label="Pinpoint" required>
        <Select
          aria-label="Pinpoint"
          placeholder="Choose a pinpoint"
          value={pinpointId}
          onChange={onPinpoint}
          options={authority.pinpoints.map((p) => ({ value: p.id, label: `${p.label} — ${p.proposition.slice(0, 80)}` }))}
        />
      </Form.Item>
      <UseFields code={code} value={use} onChange={setUse} />
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" disabled={!pinpointId || !claim} loading={save.isPending}>
          Cite in {code}
        </Button>
      </div>
    </Form>
  );
}
