import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Form, Input, Modal, Radio, Segmented, Select, Space } from "antd";
import { useEffect, useState } from "react";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { peopleApi, type PersonBrief, type PersonKind } from "@caseorg/ui/people/api";
import { PersonPicker } from "@caseorg/ui/people/PersonPicker";

const PARTY_ROLES = [
  { value: "plaintiff", label: "Plaintiff" },
  { value: "defendant", label: "Defendant" },
  { value: "petitioner", label: "Petitioner" },
  { value: "respondent", label: "Respondent" },
  { value: "third_party", label: "Third party" },
  { value: "plaintiff_cc", label: "Plaintiff by counterclaim" },
  { value: "defendant_cc", label: "Defendant by counterclaim" },
];

const CASE_ROLES = [
  { value: "lawyer", label: "Lawyer / counsel" },
  { value: "witness", label: "Witness" },
  { value: "expert", label: "Expert" },
  { value: "judge", label: "Judge / master / associate judge" },
  { value: "other", label: "Other person in case" },
];

const SIDES = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing side" },
  { value: "neutral", label: "Neutral / other" },
];

interface FormValues {
  name: string;
  short_name?: string;
  kind: PersonKind;
  email?: string;
  phone?: string;
  case_code?: string;
  role_kind: "party" | "case_role";
  party_role: string;
  case_role: string;
  title?: string;
  side: string;
}

/** Modal on /people to create a person or organization and optionally link them to a case in one step. */
export function AddPersonModal({
  open,
  defaultCaseCode,
  lockCase = false,
  onClose,
  onCreated,
}: {
  open: boolean;
  defaultCaseCode?: string;
  lockCase?: boolean;
  onClose: () => void;
  onCreated: (partyId: number) => void;
}) {
  const [form] = Form.useForm<FormValues>();
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<"new" | "link">("new");
  const [linkedPerson, setLinkedPerson] = useState<PersonBrief | null>(null);
  const { message } = App.useApp();
  const qc = useQueryClient();

  const casesQuery = useQuery({
    queryKey: ["proceedings"],
    queryFn: () => api<Proceeding[]>("proceedings"),
    enabled: open,
  });
  const proceedings = casesQuery.data ?? [];

  const caseCode = Form.useWatch("case_code", form);
  const roleKind = Form.useWatch("role_kind", form) ?? "case_role";

  useEffect(() => {
    if (!open) return;
    setMode("new");
    setLinkedPerson(null);
    form.resetFields();
    form.setFieldsValue({
      kind: "person",
      case_code: defaultCaseCode || proceedings[0]?.code || "",
      role_kind: "case_role",
      party_role: "defendant",
      case_role: "lawyer",
      side: "neutral",
    });
  }, [open, defaultCaseCode, proceedings.length]); // eslint-disable-line react-hooks/exhaustive-deps

  async function handleOk() {
    let values: FormValues;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    if (lockCase && mode === "link" && !linkedPerson) {
      message.warning("Select a person or organization to link.");
      return;
    }
    setSaving(true);
    try {
      const targetCase = values.case_code?.trim();
      let partyId: number;
      let personName: string;

      if (lockCase && mode === "link" && linkedPerson) {
        partyId = linkedPerson.party_id;
        personName = linkedPerson.name;
      } else {
        const created = await peopleApi.create({
          name: values.name.trim(),
          short_name: values.short_name?.trim() || "",
          kind: values.kind,
          proceeding: targetCase || undefined,
          create_new: true,
        });
        partyId = created.party_id;
        personName = created.name;

        const email = values.email?.trim();
        const phone = values.phone?.trim();
        if (email) {
          await peopleApi.addIdentifier(partyId, {
            kind: "email",
            value: email,
            is_contact: true,
            source: "manual",
          });
        }
        if (phone) {
          await peopleApi.addIdentifier(partyId, {
            kind: "phone",
            value: phone,
            is_contact: true,
            source: "manual",
          });
        }
      }

      if (targetCase) {
        if (values.role_kind === "party") {
          await api(`proceedings/${targetCase}/parties`, {
            method: "POST",
            body: JSON.stringify({
              party_id: partyId,
              role: values.party_role,
              side: values.side,
            }),
          });
        } else {
          await api(`proceedings/${targetCase}/case-roles`, {
            method: "POST",
            body: JSON.stringify({
              party_id: partyId,
              role: values.case_role,
              title: values.title?.trim() || "",
              side: values.side,
            }),
          });
        }
      }

      await qc.invalidateQueries({ queryKey: ["people-across"] });
      if (targetCase) {
        await qc.invalidateQueries({ queryKey: ["proceeding", targetCase] });
        await qc.invalidateQueries({ queryKey: ["party-groups", targetCase] });
        await qc.invalidateQueries({ queryKey: ["correspondence-recipients", targetCase] });
      }
      message.success(lockCase && mode === "link" ? `Linked ${personName} to this case` : `Added ${personName}`);
      onCreated(partyId);
      onClose();
    } catch (err) {
      message.error(err instanceof Error ? err.message : "Could not add person.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      title="Add person or organization"
      open={open}
      onOk={handleOk}
      onCancel={onClose}
      confirmLoading={saving}
      okText={lockCase && mode === "link" ? "Link to case" : "Add"}
      destroyOnClose
      width={520}
    >
      <Form form={form} layout="vertical" size="middle">
        {lockCase && (
          <Form.Item>
            <Segmented
              block
              value={mode}
              onChange={(v) => setMode(v as "new" | "link")}
              options={[
                { value: "new", label: "New person or organization" },
                { value: "link", label: "Link from another case" },
              ]}
            />
          </Form.Item>
        )}
        {lockCase && mode === "link" ? (
          <Form.Item
            label="Existing person or organization"
            required
            extra="Links this person record into the current case without changing their roles in other cases."
          >
            <PersonPicker
              value={linkedPerson}
              onChange={setLinkedPerson}
              placeholder="Search people or organizations across all cases…"
            />
          </Form.Item>
        ) : (
          <>
            <Form.Item name="kind" label="Type" initialValue="person">
              <Radio.Group
                optionType="button"
                options={[
                  { value: "person", label: "Person" },
                  { value: "organization", label: "Organization / firm" },
                ]}
              />
            </Form.Item>
            <Form.Item
              name="name"
              label="Full name"
              rules={[{ required: true, message: "Enter a name." }]}
            >
              <Input placeholder="Person or organisation name" autoFocus />
            </Form.Item>
            <Form.Item name="short_name" label="Short name (optional)">
              <Input placeholder="Short display name" />
            </Form.Item>
            <Space style={{ width: "100%" }} size={12}>
              <Form.Item name="email" label="Email (optional)" style={{ flex: 1 }}>
                <Input placeholder="Email address" />
              </Form.Item>
              <Form.Item name="phone" label="Phone (optional)" style={{ flex: 1 }}>
                <Input placeholder="Phone number with area code" />
              </Form.Item>
            </Space>
          </>
        )}
        {!lockCase && (
          <Form.Item
            name="case_code"
            label="Link to case"
            extra="Linking to a case lists this person in People and makes them available for correspondence and templates."
          >
            <Select
              allowClear
              placeholder="Select a case (or leave blank)"
              options={[
                { value: "", label: "No case yet (save contact only)" },
                ...proceedings.map((p) => ({ value: p.code, label: p.label || p.title || p.code })),
              ]}
            />
          </Form.Item>
        )}
        {lockCase && (
          <Form.Item name="case_code" hidden>
            <Input />
          </Form.Item>
        )}
        {caseCode && (
          <>
            <Form.Item name="role_kind" label="Capacity in this case">
              <Radio.Group
                optionType="button"
                options={[
                  { value: "case_role", label: "Lawyer, witness, or other" },
                  { value: "party", label: "Party to the claim" },
                ]}
              />
            </Form.Item>
            <Space style={{ width: "100%" }} size={12}>
              {roleKind === "party" ? (
                <Form.Item name="party_role" label="Party role" style={{ flex: 1 }}>
                  <Select options={PARTY_ROLES} />
                </Form.Item>
              ) : (
                <Form.Item name="case_role" label="Role" style={{ flex: 1 }}>
                  <Select options={CASE_ROLES} />
                </Form.Item>
              )}
              <Form.Item name="side" label="Side" style={{ flex: 1 }}>
                <Select options={SIDES} />
              </Form.Item>
            </Space>
            {roleKind === "case_role" && (
              <Form.Item name="title" label="Title / description (optional)">
                <Input placeholder="Role in this case" />
              </Form.Item>
            )}
          </>
        )}
      </Form>
    </Modal>
  );
}
