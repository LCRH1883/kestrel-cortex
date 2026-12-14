import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Col, Form, Input, Popconfirm, Row, Select, Space, Typography } from "antd";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { refreshCase } from "../refresh";
import { KIND_OPTIONS, ROLE_OPTIONS, SIDE_OPTIONS, STATUS_LABEL, partiesApi, type CaseParty, type PartyKind } from "./api";
import { PartyLawyers, PartyOrder } from "./PartyExtras";

interface Values {
  name: string;
  short_name: string;
  kind: PartyKind;
  role: string;
  side: string;
  status: string;
  added_on: string;
  representative: string;
  notes: string;
  party_notes: string;
}

const STATUS_CHOICES = (["proposed", "named", "added"] as const).map((s) => ({ value: s, label: STATUS_LABEL[s] }));

/** Right panel: one party, editable. Name, kind and general notes follow the person to other cases. */
export function PartyDetail({
  code,
  party: p,
  parties,
  onAddRole,
  onAddPerson,
  onGone,
  onSelect,
}: {
  code: string;
  party: CaseParty;
  /** Everyone in the case, for ordering within the role. */
  parties: CaseParty[];
  onAddRole: () => void;
  /** Make someone a party (from Linked people), with the Add party form filled in. */
  onAddPerson: (person: { party_id: number; name: string; kind: PartyKind }) => void;
  onGone: () => void;
  onSelect: (id: number) => void;
}) {
  const [form] = Form.useForm<Values>();
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();
  const removed = p.status === "removed";
  const refCount = p.references.reduce((n, r) => n + r.count, 0);

  useEffect(() => {
    setError(null);
    form.setFieldsValue({
      name: p.name,
      short_name: p.short_name_raw,
      kind: p.kind,
      role: p.role,
      side: p.side,
      status: removed ? "named" : p.status,
      added_on: p.added_on ?? "",
      representative: p.representative,
      notes: p.notes,
      party_notes: p.party_notes,
    });
  }, [p, removed, form]);

  // A party's name, role, side or status shows in groups, claims, relief, applications and the register too.
  const refresh = () => refreshCase(queryClient, code, "parties");
  const fail = (err: unknown) => setError(err instanceof ApiError ? err.message : "Could not save.");

  const save = useMutation({
    mutationFn: (v: Values) =>
      partiesApi.update(code, p.id, {
        name: v.name.trim(),
        short_name: (v.short_name ?? "").trim(),
        kind: v.kind,
        role: v.role,
        side: v.side as CaseParty["side"],
        ...(removed ? {} : { status: v.status as CaseParty["status"] }),
        added_on: v.added_on || null,
        representative: v.representative ?? "",
        notes: v.notes ?? "",
        party_notes: v.party_notes ?? "",
      }),
    onSuccess: async () => {
      setError(null);
      await refresh();
      message.success("Saved");
    },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => partiesApi.remove(code, p.id),
    onSuccess: async (res) => {
      await refresh();
      message.success(res.result === "deleted" ? `${p.name} taken out of the case` : `${p.name} marked as removed`);
      if (res.result === "deleted") onGone();
    },
    onError: fail,
  });
  const restore = useMutation({
    mutationFn: () => partiesApi.restore(code, p.id),
    onSuccess: refresh,
    onError: fail,
  });

  return (
    <div>
      <div className="case-detail">
        <Typography.Title level={5} style={{ margin: "4px 0 0" }}>
          {p.name} <RecordLinks code={code} source={`person:${p.party_id}`} />
        </Typography.Title>
        <Typography.Text type="secondary">
          {p.kind === "organization" ? "Organization" : "Person"} · {p.role_label} · {STATUS_LABEL[p.status]}
          {removed && p.removed_on ? ` on ${p.removed_on}` : ""}
        </Typography.Text>
        {error && <Alert type="error" showIcon message={error} style={{ margin: "8px 0" }} />}
      </div>

      <PanelSection title="Details">
        <Form<Values> form={form} name="party-detail" layout="vertical" size="small" onFinish={(v) => save.mutate(v)}>
          <Form.Item
            name="name"
            label="Name"
            extra={p.other_cases.length ? "Changes the name in every case." : undefined}
            rules={[
              { required: true, whitespace: true, message: "Enter the name" },
              { max: 200, message: "Max 200 characters" },
            ]}
          >
            <Input />
          </Form.Item>
          <Row gutter={8}>
            <Col span={14}>
              <Form.Item name="short_name" label="Short name" rules={[{ max: 60, message: "Max 60 characters" }]}>
                <Input />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item name="kind" label="Kind">
                <Select options={KIND_OPTIONS} />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={8}>
            <Col span={14}>
              <Form.Item name="role" label="Role">
                <Select options={ROLE_OPTIONS.map(({ value, label }) => ({ value, label }))} />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item name="side" label="Side">
                <Select options={SIDE_OPTIONS} />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={8}>
            <Col span={14}>
              <Form.Item
                name="status"
                label="Status"
                extra={removed ? "Restore the party to change this." : "Proposed until a filed pleading names them."}
              >
                <Select options={STATUS_CHOICES} disabled={removed} />
              </Form.Item>
            </Col>
            <Col span={10}>
              <Form.Item name="added_on" label="Added on">
                <Input type="date" />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item
            name="representative"
            label="Representative"
            extra="e.g. litigation guardian"
            rules={[{ max: 200, message: "Max 200 characters" }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="notes" label="Notes for this case">
            <Input.TextArea autoSize={{ minRows: 2, maxRows: 10 }} />
          </Form.Item>
          <Form.Item name="party_notes" label="General notes" extra="Follow this person or organization to other cases.">
            <Input.TextArea autoSize={{ minRows: 2, maxRows: 10 }} />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            Save
          </Button>
        </Form>
      </PanelSection>

      <PartyOrder code={code} party={p} parties={parties} />

      <PartyLawyers code={code} partyId={p.id} />

      <PersonDetails
        partyId={p.party_id}
        caseCode={code}
        name={p.name}
        partyIds={new Set(parties.filter((x) => x.status !== "removed").map((x) => x.party_id))}
        onMakeParty={(b) => onAddPerson({ party_id: b.party_id, name: b.name, kind: b.kind as PartyKind })}
      />

      <PanelSection title="Referred to by" count={refCount}>
        {p.references.length === 0 ? (
          <p className="case-missing" style={{ margin: 0 }}>
            Nothing refers to this party yet.
          </p>
        ) : (
          <ul className="case-refs">
            {p.references.map((r) => (
              <li key={r.model}>
                {refHref(code, p.id, r.model) ? (
                  <Link to={refHref(code, p.id, r.model)!}>
                    <span className="num">{r.count}</span> {r.label}
                  </Link>
                ) : (
                  <>
                    <span className="num">{r.count}</span> {r.label}
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Roles in this case" count={p.other_roles.length + 1}>
        <PropertyList labelWidth={140}>
          <Prop label={p.role_label}>{STATUS_LABEL[p.status]} · this entry</Prop>
          {p.other_roles.map((r) => (
            <Prop key={r.id} label={r.role_label}>
              <Button type="link" size="small" style={{ padding: 0, height: "auto" }} onClick={() => onSelect(r.id)}>
                {STATUS_LABEL[r.status]} · open
              </Button>
            </Prop>
          ))}
        </PropertyList>
        <Button size="small" style={{ marginTop: 8 }} onClick={onAddRole}>
          Add another role
        </Button>
      </PanelSection>

      {p.other_cases.length > 0 && (
        <PanelSection title="Other cases" count={p.other_cases.length}>
          <PropertyList labelWidth={140}>
            {p.other_cases.map((c) => (
              <Prop key={`${c.code}-${c.role_label}`} label={<Link to={`/c/${c.code}/case/parties`}>{c.label}</Link>}>
                {c.role_label}
              </Prop>
            ))}
          </PropertyList>
        </PanelSection>
      )}

      <PanelSection title={removed ? "Removed from case" : "Leave the case"}>
        {removed ? (
          <Space direction="vertical" size={4}>
            <span>Kept because other records refer to this party.</span>
            <Button size="small" loading={restore.isPending} onClick={() => restore.mutate()}>
              Restore to the case
            </Button>
          </Space>
        ) : (
          <Popconfirm
            title={`Remove ${p.name} from this case?`}
            description={
              refCount > 0
                ? "Other records refer to this party, so it is kept and marked Removed."
                : "Nothing refers to this party, so it is taken out of the case. The person stays in your records."
            }
            okText="Remove"
            onConfirm={() => remove.mutate()}
          >
            <Button size="small" danger loading={remove.isPending}>
              Remove from case
            </Button>
          </Popconfirm>
        )}
      </PanelSection>
    </div>
  );
}

/** Where a kind of reference is listed, so "Referred to by" rows open it. Unknown kinds stay plain text. */
function refHref(code: string, partyId: number, model: string): string | null {
  const c = `/c/${encodeURIComponent(code)}`;
  const app = model.split(".")[0];
  if (model === "register.DocumentFamily") return `${c}/documents?party=${partyId}`;
  if (model === "people.CaseRole") return `${c}/case/lawyers`;
  if (app === "relief") return `${c}/case/relief`;
  if (app === "applications") return `${c}/applications`;
  if (model === "cases.ClaimParty" || model === "cases.Position" || model === "cases.ClaimIssue") return `${c}/claims`;
  if (model === "intake.PleadingDraftParty") return `${c}/case`;
  return null;
}
