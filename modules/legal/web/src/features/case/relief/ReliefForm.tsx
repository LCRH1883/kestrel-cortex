import { useQuery } from "@tanstack/react-query";
import { Col, Form, Input, Row, Select } from "antd";
import type { FormInstance } from "antd";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RELIEF_KINDS, RELIEF_STATUSES, type ReliefBody } from "./api";

export interface ReliefValues {
  kind: string;
  wording: string;
  amount: string;
  currency: string;
  status: string;
  claims: string[];
  notes: string;
}

/** Kind, wording as pleaded, optional amount, status, the claims it rests on, and notes. */
export function ReliefForm({
  code,
  form,
  formName,
  withStatus,
  onFinish,
}: {
  code: string;
  form: FormInstance<ReliefValues>;
  formName: string;
  withStatus: boolean;
  onFinish: (v: ReliefValues) => void;
}) {
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });
  return (
    <Form<ReliefValues> form={form} name={formName} layout="vertical" size="small" onFinish={onFinish}>
      <Row gutter={8}>
        <Col span={withStatus ? 12 : 24}>
          <Form.Item name="kind" label="Kind">
            <Select options={RELIEF_KINDS} />
          </Form.Item>
        </Col>
        {withStatus && (
          <Col span={12}>
            <Form.Item name="status" label="Status">
              <Select options={RELIEF_STATUSES} />
            </Form.Item>
          </Col>
        )}
      </Row>
      <Form.Item
        name="wording"
        label="Wording"
        extra="As it should read in the pleading's relief section."
        rules={[{ required: true, whitespace: true, message: "Write the relief as it should read." }, { max: 5000 }]}
      >
        <Input.TextArea autoSize={{ minRows: 2, maxRows: 10 }} placeholder="Describe the relief sought" />
      </Form.Item>
      <Row gutter={8}>
        <Col span={16}>
          <Form.Item
            name="amount"
            label="Amount (optional)"
            rules={[{ pattern: /^\d+(\.\d{1,2})?$/, message: "A number such as 25000 or 1250.50." }]}
          >
            <Input inputMode="decimal" />
          </Form.Item>
        </Col>
        <Col span={8}>
          <Form.Item name="currency" label="Currency" rules={[{ pattern: /^[A-Za-z]{3}$/, message: "Three letters, e.g. CAD." }]}>
            <Input maxLength={3} />
          </Form.Item>
        </Col>
      </Row>
      <Form.Item name="claims" label="Rests on claims" extra="Leave empty for general relief, such as costs or interest.">
        <Select
          mode="multiple"
          allowClear
          placeholder="General relief"
          loading={claims.isPending}
          options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
        />
      </Form.Item>
      <Form.Item name="notes" label="Notes">
        <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} />
      </Form.Item>
    </Form>
  );
}

export function reliefBody(v: ReliefValues, withStatus: boolean): ReliefBody {
  return {
    kind: v.kind,
    wording: v.wording.trim(),
    amount: v.amount ? v.amount.trim() : null,
    currency: (v.currency ?? "").trim().toUpperCase(),
    ...(withStatus ? { status: v.status } : {}),
    claims: v.claims ?? [],
    notes: v.notes ?? "",
  };
}
