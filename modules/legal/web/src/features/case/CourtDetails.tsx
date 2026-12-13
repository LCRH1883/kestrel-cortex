import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Checkbox, Col, Form, Input, Row, Select } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";
import { proceedingName } from "@caseorg/ui/cases/proceedingName";
import { DeleteCaseModal } from "./CaseTrash";

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "stayed", label: "Stayed" },
  { value: "closed", label: "Closed" },
];

interface Values {
  label: string;
  title: string;
  title_from_parties: boolean;
  court: string;
  registry: string;
  court_file_number: string;
  code: string;
  status: string;
}

/** Court details: every field optional except the label; saved together. */
export function CourtDetails({ proceeding: p }: { proceeding: Proceeding }) {
  const [form] = Form.useForm<Values>();
  const { message } = AntApp.useApp();
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const fromParties = Form.useWatch("title_from_parties", form);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    form.setFieldsValue({
      label: p.label,
      title: p.title,
      title_from_parties: !p.title_is_custom,
      court: p.court,
      registry: p.registry,
      court_file_number: p.court_file_number,
      code: p.code,
      status: p.status,
    });
  }, [p, form]);

  const save = useMutation({
    mutationFn: (v: Values) =>
      api<Proceeding>(`proceedings/${encodeURIComponent(p.code)}`, {
        method: "PATCH",
        body: JSON.stringify({
          label: v.label.trim(),
          title_is_custom: !v.title_from_parties,
          ...(v.title_from_parties ? {} : { title: (v.title ?? "").trim() }),
          court: (v.court ?? "").trim(),
          registry: (v.registry ?? "").trim(),
          court_file_number: (v.court_file_number ?? "").trim(),
          status: v.status,
          ...(v.code.trim() !== p.code ? { code: v.code.trim() } : {}),
        }),
      }),
    onSuccess: async (saved) => {
      setError(null);
      queryClient.setQueryData(["proceeding", saved.code], saved);
      await queryClient.invalidateQueries({ queryKey: ["proceedings"] });
      message.success("Saved");
      if (saved.code !== p.code) navigate(`/c/${saved.code}/case/details`, { replace: true });
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });

  return (
    <>
      <h1 className="case-title">Court details</h1>
      <p className="case-sub">Only the label is needed. Add the rest when you know it, for example when you file.</p>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form<Values> form={form} name="court-details" layout="vertical" size="small" className="case-form" onFinish={(v) => save.mutate(v)}>
        <Form.Item
          name="label"
          label="Case label"
          rules={[
            { required: true, whitespace: true, message: "Give the case a name" },
            { max: 200, message: "Max 200 characters" },
          ]}
        >
          <Input />
        </Form.Item>
        <Form.Item
          name="title"
          label="Title (style of cause)"
          style={{ marginBottom: 4 }}
          rules={[{ max: 300, message: "Max 300 characters" }]}
        >
          <Input placeholder="Case title as filed" disabled={fromParties} />
        </Form.Item>
        <Form.Item name="title_from_parties" valuePropName="checked">
          <Checkbox>Build the title from the parties</Checkbox>
        </Form.Item>
        <Row gutter={12}>
          <Col span={14}>
            <Form.Item name="court" label="Court" rules={[{ max: 120, message: "Max 120 characters" }]}>
              <Input placeholder="Full court name" />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item name="registry" label="Registry" rules={[{ max: 60, message: "Max 60 characters" }]}>
              <Input placeholder="Registry location" />
            </Form.Item>
          </Col>
        </Row>
        <Row gutter={12}>
          <Col span={14}>
            <Form.Item
              name="court_file_number"
              label="Court file number"
              extra="Given by the registry when the first pleading is filed."
              rules={[{ max: 60, message: "Max 60 characters" }]}
            >
              <Input placeholder="Court file number" />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item name="status" label="Status">
              <Select options={STATUS_OPTIONS} />
            </Form.Item>
          </Col>
        </Row>
        <Form.Item
          name="code"
          label="Short code"
          extra="Used in links. Old links keep working after a change."
          rules={[
            { required: true, message: "Enter a code" },
            { max: 20, message: "Max 20 characters" },
            { pattern: /^[A-Za-z0-9_-]+$/, message: "Letters, digits, - or _ only" },
          ]}
        >
          <Input style={{ maxWidth: 200 }} />
        </Form.Item>
        <Button type="primary" htmlType="submit" loading={save.isPending}>
          Save
        </Button>
      </Form>
      <h2 className="case-h" style={{ marginTop: 32 }}>
        Delete this case
      </h2>
      <p className="case-sub">
        Moves the case to Deleted cases, where you can restore it or erase it for good. Evidence it shares with
        another case stays there.
      </p>
      <Button danger onClick={() => setDeleting(true)}>
        Delete case…
      </Button>
      <DeleteCaseModal
        code={p.code}
        label={proceedingName(p)}
        open={deleting}
        onClose={() => setDeleting(false)}
        onDeleted={() => navigate("/", { replace: true })}
      />
    </>
  );
}
