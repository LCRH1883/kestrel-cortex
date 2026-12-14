import { Col, Form, Input, Row, Select } from "antd";
import type { FormInstance } from "antd";
import { PersonPicker } from "@caseorg/ui/people/PersonPicker";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import type { PersonBrief } from "@caseorg/ui/people/api";
import type { CaseParty } from "../parties/api";
import { CONNECTION_OPTIONS, OTHER_ROLE_OPTIONS, ROLE_SIDE_OPTIONS } from "./api";

export interface CaseRoleValues {
  role: string;
  title: string;
  side: string;
  connection: string;
  status: string;
  acts_for: number[];
  valid_from: string;
  valid_to: string;
  note: string;
}

/**
 * Fields for a lawyer or another person's role in the case. The person and the firm are chosen with
 * PersonPicker outside the form's own fields, so new names go through the similar-name check.
 */
export function CaseRoleForm({
  form,
  caseCode,
  lawyers,
  parties,
  person,
  firm,
  onFirm,
  onFinish,
  formName = "case-role",
}: {
  form: FormInstance<CaseRoleValues>;
  caseCode?: string;
  lawyers: boolean;
  parties: CaseParty[];
  person?: { value: PersonBrief | null; onChange: (p: PersonBrief | null) => void };
  firm: PersonBrief | null;
  onFirm: (p: PersonBrief | null) => void;
  onFinish: (v: CaseRoleValues) => void;
  /** Unique per page, so field ids (and their labels) don't clash. */
  formName?: string;
}) {
  const active = parties.filter((p) => p.status !== "removed");
  return (
    <Form<CaseRoleValues> form={form} name={formName} layout="vertical" size="small" onFinish={onFinish}>
      {person && (
        <Form.Item label={lawyers ? "Lawyer" : "Person or organization"} required htmlFor={`${formName}-person`}>
          <PersonPicker
            id={`${formName}-person`}
            caseCode={caseCode}
            value={person.value}
            onChange={person.onChange}
            kind={lawyers ? "person" : undefined}
          />
        </Form.Item>
      )}
      {!lawyers && (
        <Row gutter={8}>
          <Col span={12}>
            <Form.Item name="role" label="Role in the case">
              <Select options={OTHER_ROLE_OPTIONS} />
            </Form.Item>
          </Col>
          <Col span={12}>
            <Form.Item name="connection" label="Connection">
              <Select options={CONNECTION_OPTIONS} />
            </Form.Item>
          </Col>
        </Row>
      )}
      <Row gutter={8}>
        <Col span={12}>
          <Form.Item name="title" label={lawyers ? "Title" : "Description"} rules={[{ max: 120 }]}>
            <Input placeholder={lawyers ? "Legal role" : "Role in this case"} />
          </Form.Item>
        </Col>
        <Col span={12}>
          <Form.Item name="side" label="Side">
            <Select options={ROLE_SIDE_OPTIONS} />
          </Form.Item>
        </Col>
      </Row>
      {lawyers && (
        <>
          <Form.Item label="Firm" htmlFor={`${formName}-firm`}>
            <PersonPicker
              id={`${formName}-firm`}
              caseCode={caseCode}
              value={firm}
              onChange={onFirm}
              kind="organization"
              placeholder="Type the firm's name"
            />
          </Form.Item>
          <Form.Item name="acts_for" label="Acts for">
            {active.length === 0 ? (
              <span className="case-missing">Add the parties first, then choose who this lawyer acts for.</span>
            ) : (
              <PartyIdsSelect label="Acts for" parties={parties} />
            )}
          </Form.Item>
        </>
      )}
      <Row gutter={8}>
        <Col span={12}>
          <Form.Item name="valid_from" label={lawyers ? "Acting from" : "From"}>
            <Input type="date" />
          </Form.Item>
        </Col>
        <Col span={12}>
          <Form.Item name="valid_to" label={lawyers ? "Stopped acting" : "Until"}>
            <Input type="date" />
          </Form.Item>
        </Col>
      </Row>
      <Form.Item name="note" label="Notes for this case">
        <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} />
      </Form.Item>
    </Form>
  );
}

export function roleBody(v: CaseRoleValues, lawyers: boolean, firm: PersonBrief | null) {
  return {
    role: lawyers ? "lawyer" : v.role,
    title: v.title ?? "",
    side: v.side as "ours",
    ...(lawyers ? { acts_for: v.acts_for ?? [], firm_id: firm?.party_id ?? null } : { connection: v.connection as "participant" }),
    valid_from: v.valid_from || null,
    valid_to: v.valid_to || null,
    note: v.note ?? "",
  };
}
