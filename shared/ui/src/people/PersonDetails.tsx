import { DeleteOutlined, EditOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Col, Form, Input, Modal, Popconfirm, Row, Select, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PanelSection } from "../shell/parts";
import {
  ADDRESS_KINDS,
  CONTACT_KINDS,
  CONTACT_LABELS,
  LINK_KINDS,
  addressLine,
  peopleApi,
  type Address,
  type Identifier,
  type PersonBrief,
  type PersonLink,
} from "./api";
import { PersonMerge } from "./PersonMerge";
import { PersonPicker } from "./PersonPicker";
import "./people.css";

type Editing =
  | { type: "contact"; item?: Identifier }
  | { type: "address"; item?: Address }
  | { type: "link"; item?: PersonLink }
  | null;

/**
 * Contact details, addresses and links to other people and organizations, for one person or
 * organization. They follow the person to every case; an address can also be for one case only.
 */
export function PersonDetails({
  partyId,
  caseCode,
  name,
  onMakeParty,
  partyIds,
}: {
  partyId: number;
  caseCode?: string;
  name: string;
  /** Offer "Make a party" on linked people who aren't parties to the case yet. */
  onMakeParty?: (person: PersonBrief) => void;
  /** People (party ids) already parties to the case. */
  partyIds?: Set<number>;
}) {
  const queryClient = useQueryClient();
  const key = ["person", partyId, caseCode ?? ""];
  const person = useQuery({ queryKey: key, queryFn: () => peopleApi.get(partyId, caseCode) });
  const [editing, setEditing] = useState<Editing>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["person", partyId] });

  const del = useMutation({
    mutationFn: (job: () => Promise<unknown>) => job(),
    onSuccess: refresh,
  });

  if (!person.data) return <Skeleton active paragraph={{ rows: 3 }} style={{ padding: 14 }} />;
  const p = person.data;
  const contacts = p.identifiers.filter((i) => i.is_contact || i.kind === "alias");
  const actions = (onEdit: () => void, onDelete: () => Promise<unknown>, what: string) => (
    <span style={{ flex: "none" }}>
      <Button size="small" type="text" icon={<EditOutlined />} aria-label={`Edit ${what}`} onClick={onEdit} />
      <Popconfirm title={`Delete this ${what}?`} okText="Delete" onConfirm={() => del.mutate(onDelete)}>
        <Button size="small" type="text" icon={<DeleteOutlined />} aria-label={`Delete ${what}`} />
      </Popconfirm>
    </span>
  );
  const addButton = (label: string, onClick: () => void) => (
    <Button size="small" type="text" icon={<PlusOutlined />} aria-label={label} onClick={onClick} />
  );

  return (
    <>
      <PanelSection
        title="Contact details"
        count={contacts.length}
        extra={addButton("Add contact detail", () => setEditing({ type: "contact" }))}
      >
        {contacts.length === 0 ? (
          <p className="people-empty">No phone, email or other names recorded.</p>
        ) : (
          <ul className="people-list">
            {contacts.map((i) => (
              <li key={i.id}>
                <span className="people-item-main">
                  {i.value}
                  <div className="people-item-meta">
                    {[i.kind_label, CONTACT_LABELS.find((l) => l.value === i.label && l.value)?.label, i.note]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </span>
                {actions(
                  () => setEditing({ type: "contact", item: i }),
                  () => peopleApi.deleteIdentifier(partyId, i.id),
                  "contact detail",
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection
        title="Addresses"
        count={p.addresses.length}
        extra={addButton("Add address", () => setEditing({ type: "address" }))}
      >
        {p.addresses.length === 0 ? (
          <p className="people-empty">No addresses recorded.</p>
        ) : (
          <ul className="people-list">
            {p.addresses.map((a) => (
              <li key={a.id}>
                <span className="people-item-main">
                  {addressLine(a)}
                  <div className="people-item-meta">
                    {[a.kind_label, a.proceeding ? "this case only" : null, a.valid_to ? `until ${a.valid_to}` : null, a.note]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </span>
                {actions(
                  () => setEditing({ type: "address", item: a }),
                  () => peopleApi.deleteAddress(partyId, a.id),
                  "address",
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection
        title="Linked people and organizations"
        count={p.links.length}
        extra={addButton("Add link", () => setEditing({ type: "link" }))}
      >
        {p.links.length === 0 ? (
          <p className="people-empty">No links recorded, e.g. directors, employer or parent company.</p>
        ) : (
          <ul className="people-list">
            {p.links.map((l) => (
              <li key={l.id}>
                <span className="people-item-main">
                  {l.direction === "out" ? (
                    <>
                      {l.kind_label} <strong>{l.other.name}</strong>
                    </>
                  ) : (
                    <>
                      <strong>{l.other.name}</strong> is {l.kind_label.toLowerCase()} {name}
                    </>
                  )}
                  <div className="people-item-meta">
                    {[l.description, l.valid_from && `from ${l.valid_from}`, l.valid_to && `until ${l.valid_to}`, l.note]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                  {onMakeParty && !partyIds?.has(l.other.party_id) && (
                    <Button type="link" size="small" style={{ padding: 0, height: "auto" }} onClick={() => onMakeParty(l.other)}>
                      Make a party
                    </Button>
                  )}
                </span>
                {actions(
                  () => setEditing({ type: "link", item: l }),
                  () => peopleApi.deleteLink(partyId, l.id),
                  "link",
                )}
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PersonMerge partyId={partyId} name={name} kind={p.kind} caseCode={caseCode} mergedInto={p.merged_into} />

      <EditModal partyId={partyId} name={name} caseCode={caseCode} editing={editing} onClose={() => setEditing(null)} onSaved={refresh} />
    </>
  );
}

function EditModal({
  partyId,
  name,
  caseCode,
  editing,
  onClose,
  onSaved,
}: {
  partyId: number;
  name: string;
  caseCode?: string;
  editing: Editing;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [form] = Form.useForm();
  const [error, setError] = useState<string | null>(null);
  const [other, setOther] = useState<PersonBrief | null>(null);

  useEffect(() => {
    if (!editing) return;
    setError(null);
    form.resetFields();
    if (editing.type === "contact") {
      form.setFieldsValue(editing.item ?? { kind: "email", label: "" });
    } else if (editing.type === "address") {
      form.setFieldsValue(
        editing.item
          ? { ...editing.item, this_case: !!editing.item.proceeding }
          : { kind: "business", this_case: !!caseCode },
      );
    } else {
      setOther(editing.item?.other ?? null);
      form.setFieldsValue(editing.item ?? { kind: "director", direction: "out" });
    }
  }, [editing, form]);

  const save = useMutation({
    mutationFn: async (v: Record<string, unknown>) => {
      if (!editing) return;
      if (editing.type === "contact") {
        const body = { kind: v.kind as string, value: v.value as string, label: (v.label as string) ?? "", note: (v.note as string) ?? "" };
        return editing.item
          ? peopleApi.updateIdentifier(partyId, editing.item.id, body)
          : peopleApi.addIdentifier(partyId, { ...body, is_contact: true });
      }
      if (editing.type === "address") {
        const { this_case, ...rest } = v;
        const body = { ...rest, proceeding: this_case && caseCode ? caseCode : null } as Partial<Address>;
        return editing.item ? peopleApi.updateAddress(partyId, editing.item.id, body) : peopleApi.addAddress(partyId, body);
      }
      const body = {
        kind: v.kind as string,
        description: (v.description as string) ?? "",
        valid_from: (v.valid_from as string) || null,
        valid_to: (v.valid_to as string) || null,
        note: (v.note as string) ?? "",
      };
      if (editing.item) return peopleApi.updateLink(partyId, editing.item.id, body);
      if (!other) throw new ApiError(400, "Choose the other person or organization.");
      return peopleApi.addLink(partyId, { ...body, other_party_id: other.party_id, direction: v.direction as "out" | "in" });
    },
    onSuccess: () => {
      onSaved();
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });

  const title = !editing
    ? ""
    : `${editing.item ? "Edit" : "Add"} ${editing.type === "contact" ? "contact detail" : editing.type === "address" ? "address" : "link"}`;

  return (
    <Modal open={!!editing} title={title} okText="Save" onOk={() => form.submit()} onCancel={onClose} confirmLoading={save.isPending} destroyOnHidden>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form form={form} name="person-edit" layout="vertical" size="small" onFinish={(v) => save.mutate(v)}>
        {editing?.type === "contact" && (
          <>
            <Row gutter={8}>
              <Col span={12}>
                <Form.Item name="kind" label="Kind">
                  <Select options={CONTACT_KINDS} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="label" label="Label">
                  <Select options={CONTACT_LABELS} />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="value" label="Value" rules={[{ required: true, whitespace: true, message: "Enter it" }, { max: 300 }]}>
              <Input />
            </Form.Item>
            <Form.Item name="note" label="Note" rules={[{ max: 300 }]}>
              <Input />
            </Form.Item>
          </>
        )}
        {editing?.type === "address" && (
          <>
            <Row gutter={8}>
              <Col span={14}>
                <Form.Item name="kind" label="Kind">
                  <Select options={ADDRESS_KINDS} />
                </Form.Item>
              </Col>
              <Col span={10}>
                {caseCode && (
                  <Form.Item name="this_case" label=" " valuePropName="checked">
                    <Checkbox>For this case only</Checkbox>
                  </Form.Item>
                )}
              </Col>
            </Row>
            <Form.Item name="line1" label="Street" rules={[{ max: 200 }]}>
              <Input />
            </Form.Item>
            <Form.Item name="line2" label="Unit, floor or c/o" rules={[{ max: 200 }]}>
              <Input />
            </Form.Item>
            <Row gutter={8}>
              <Col span={10}>
                <Form.Item name="city" label="City" rules={[{ max: 100 }]}>
                  <Input />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="region" label="Province or state" rules={[{ max: 100 }]}>
                  <Input />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="postal_code" label="Postal code" rules={[{ max: 20 }]}>
                  <Input />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={8}>
              <Col span={10}>
                <Form.Item name="country" label="Country" rules={[{ max: 100 }]}>
                  <Input />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="valid_from" label="From">
                  <Input type="date" />
                </Form.Item>
              </Col>
              <Col span={7}>
                <Form.Item name="valid_to" label="Until">
                  <Input type="date" />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="source" label="Where this came from" rules={[{ max: 200 }]}>
              <Input placeholder="Source of this information" />
            </Form.Item>
            <Form.Item name="note" label="Note">
              <Input.TextArea autoSize={{ minRows: 1, maxRows: 6 }} />
            </Form.Item>
          </>
        )}
        {editing?.type === "link" && (
          <>
            {!editing.item && (
              <>
                <Form.Item name="direction" label="Which way">
                  <Select
                    options={[
                      { value: "out", label: `${name} is …` },
                      { value: "in", label: `… is linked to ${name}` },
                    ]}
                  />
                </Form.Item>
                <Form.Item label="Other person or organization" required htmlFor="person-edit-other">
                  <PersonPicker id="person-edit-other" value={other} onChange={setOther} caseCode={caseCode} />
                </Form.Item>
              </>
            )}
            <Row gutter={8}>
              <Col span={12}>
                <Form.Item name="kind" label="Link">
                  <Select options={LINK_KINDS} />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="description" label="Title or detail" rules={[{ max: 200 }]}>
                  <Input placeholder="Job title" />
                </Form.Item>
              </Col>
            </Row>
            <Row gutter={8}>
              <Col span={12}>
                <Form.Item name="valid_from" label="From">
                  <Input type="date" />
                </Form.Item>
              </Col>
              <Col span={12}>
                <Form.Item name="valid_to" label="Until">
                  <Input type="date" />
                </Form.Item>
              </Col>
            </Row>
            <Form.Item name="note" label="Note">
              <Input.TextArea autoSize={{ minRows: 1, maxRows: 6 }} />
            </Form.Item>
          </>
        )}
      </Form>
    </Modal>
  );
}
