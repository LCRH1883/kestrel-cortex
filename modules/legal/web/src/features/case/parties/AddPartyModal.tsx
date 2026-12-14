import { useMutation, useQuery } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Col, Form, Input, Modal, Row, Select, Typography } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { KIND_OPTIONS, ROLE_OPTIONS, SIDE_OPTIONS, partiesApi, type NewPartySpec, type PartyKind, type SimilarParty } from "./api";

interface Values {
  name: string;
  short_name?: string;
  kind: PartyKind;
  role: string;
  side: string;
}

/** For "Add role": the person or organization is fixed and only the role and side are asked. */
export interface FixedParty {
  party_id: number;
  name: string;
  kind: PartyKind;
}

/**
 * Add a party to the case. While typing, people and organizations already recorded with a close name
 * are listed; the user picks one or says it's someone new. Nobody is reused or duplicated silently.
 */
export function AddPartyModal({
  code,
  open,
  fixed,
  defaultRole = "plaintiff",
  onClose,
  onAdded,
}: {
  code: string;
  open: boolean;
  fixed?: FixedParty;
  defaultRole?: string;
  onClose: () => void;
  onAdded: (id: number) => void;
}) {
  const [form] = Form.useForm<Values>();
  const [error, setError] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<SimilarParty[] | null>(null);
  const [includeOther, setIncludeOther] = useState(false);
  const name = Form.useWatch("name", form) ?? "";
  const kind = Form.useWatch("kind", form);
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    if (!open) return;
    setError(null);
    setCandidates(null);
    setIncludeOther(false);
    form.resetFields();
    const role = ROLE_OPTIONS.find((r) => r.value === defaultRole) ?? ROLE_OPTIONS[0];
    form.setFieldsValue({
      name: fixed?.name ?? "",
      kind: fixed?.kind ?? (role.value === "plaintiff" ? "person" : "organization"),
      role: role.value,
      side: role.side,
    });
  }, [open, fixed, defaultRole, form]);

  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(name.trim()), 300);
    return () => window.clearTimeout(t);
  }, [name]);

  const similarScope = includeOther ? undefined : code;
  const similar = useQuery({
    queryKey: ["parties-similar", debounced, kind, similarScope ?? "all"],
    queryFn: () => partiesApi.similar(debounced, kind, similarScope),
    enabled: open && !fixed && debounced.length >= 3,
  });
  const shown = candidates ?? (fixed ? [] : similar.data ?? []);

  const add = useMutation({
    mutationFn: (spec: NewPartySpec) => partiesApi.add(code, spec),
    onSuccess: (res) => {
      onAdded(res.added_id);
      onClose();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 409 && Array.isArray(err.data?.candidates)) {
        setCandidates(err.data.candidates as SimilarParty[]);
        setError(null);
        return;
      }
      setError(err instanceof ApiError ? err.message : "Could not add the party.");
    },
  });

  const caseFields = () => {
    const v = form.getFieldsValue();
    return { role: v.role, side: v.side, kind: v.kind };
  };
  const pickExisting = (c: SimilarParty) => add.mutate({ ...caseFields(), kind: c.kind, party_id: c.party_id });
  const submit = (v: Values, createNew = false) =>
    add.mutate(
      fixed
        ? { party_id: fixed.party_id, kind: fixed.kind, role: v.role, side: v.side }
        : {
            name: v.name.trim(),
            short_name: v.short_name?.trim() || undefined,
            kind: v.kind,
            role: v.role,
            side: v.side,
            create_new: createNew,
            include_other_cases: includeOther || undefined,
          },
    );

  return (
    <Modal
      open={open}
      title={fixed ? `Add a role for ${fixed.name}` : "Add party"}
      onCancel={onClose}
      destroyOnHidden
      width={560}
      footer={[
        <Button key="cancel" onClick={onClose}>
          Cancel
        </Button>,
        candidates && candidates.length > 0 ? (
          <Button key="new" type="primary" loading={add.isPending} onClick={() => submit(form.getFieldsValue(), true)}>
            None of these: add as new
          </Button>
        ) : (
          <Button key="add" type="primary" loading={add.isPending} onClick={() => form.submit()}>
            Add party
          </Button>
        ),
      ]}
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Form<Values>
        form={form}
        name="add-party"
        layout="vertical"
        size="small"
        onFinish={(v) => submit(v)}
        onValuesChange={(changed) => {
          if ("name" in changed || "kind" in changed) setCandidates(null);
          if ("role" in changed) {
            const role = ROLE_OPTIONS.find((r) => r.value === changed.role);
            if (role) form.setFieldValue("side", role.side);
          }
        }}
      >
        <Row gutter={8}>
          <Col span={16}>
            <Form.Item
              name="name"
              label="Name"
              rules={[
                { required: true, whitespace: true, message: "Enter the name" },
                { max: 200, message: "Max 200 characters" },
              ]}
            >
              <Input placeholder="Full legal name" disabled={!!fixed} autoFocus={!fixed} />
            </Form.Item>
          </Col>
          <Col span={8}>
            <Form.Item name="kind" label="Kind">
              <Select options={KIND_OPTIONS} disabled={!!fixed} />
            </Form.Item>
          </Col>
        </Row>
        {!fixed && (
          <Form.Item name="short_name" label="Short name (optional)" rules={[{ max: 60, message: "Max 60 characters" }]}>
            <Input placeholder="Short party name" />
          </Form.Item>
        )}
        <Row gutter={8}>
          <Col span={14}>
            <Form.Item name="role" label="Role in this case">
              <Select options={ROLE_OPTIONS.map(({ value, label }) => ({ value, label }))} />
            </Form.Item>
          </Col>
          <Col span={10}>
            <Form.Item name="side" label="Side">
              <Select options={SIDE_OPTIONS} />
            </Form.Item>
          </Col>
        </Row>
        {!fixed && (
          <Checkbox
            checked={includeOther}
            onChange={(e) => {
              setIncludeOther(e.target.checked);
              setCandidates(null);
            }}
            style={{ marginBottom: 8 }}
          >
            Link to a person or organization from another case
          </Checkbox>
        )}
      </Form>

      {shown.length > 0 && (
        <section aria-live="polite" className="case-similar">
          <Typography.Text strong>
            {candidates ? "Is this one of these?" : "Already recorded with a similar name"}
          </Typography.Text>
          <ul>
            {shown.map((c) => (
              <li key={c.party_id}>
                <span>
                  {c.name}
                  <span className="case-missing">
                    {" "}
                    · {c.kind === "organization" ? "Organization" : "Person"}
                    {c.score === 1 ? " · same name" : ""}
                    {c.cases?.length ? ` · in ${c.cases.join(", ")}` : ""}
                  </span>
                </span>
                <Button size="small" onClick={() => pickExisting(c)} loading={add.isPending}>
                  Use this one
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Modal>
  );
}
