import { PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Form, Modal, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import type { PersonBrief } from "@caseorg/ui/people/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import type { CaseParty } from "../parties/api";
import { caseRolesApi, type CaseRole } from "./api";
import { CaseRoleForm, roleBody, type CaseRoleValues } from "./CaseRoleForm";

const SIDE_LABEL: Record<string, string> = { ours: "Our side", opposing: "Opposing", neutral: "Neutral", unknown: "" };

/** Centre of the Lawyers or Other people section. */
export function CaseRolesSection({
  code,
  lawyers,
  roles,
  loading,
  parties,
  selectedId,
  onSelect,
  onAdded,
}: {
  code: string;
  lawyers: boolean;
  roles: CaseRole[] | undefined;
  loading: boolean;
  parties: CaseParty[];
  selectedId?: number;
  onSelect: (id: number) => void;
  onAdded: (id: number) => void;
}) {
  const [adding, setAdding] = useState(false);
  const list = roles ?? [];
  const current = list.filter((r) => r.is_current);
  const past = list.filter((r) => !r.is_current);

  const row = (r: CaseRole) => (
    <ListRow
      key={r.id}
      selected={r.id === selectedId}
      title={r.person.name}
      meta={
        lawyers
          ? [r.firm?.name, r.acts_for.length ? `for ${r.acts_for.map((a) => a.name).join(", ")}` : "acts for —"]
              .filter(Boolean)
              .join(" · ")
          : [r.title, SIDE_LABEL[r.side]].filter(Boolean).join(" · ")
      }
      trailing={lawyers ? r.title || undefined : r.role_label}
      onClick={() => onSelect(r.id)}
    />
  );

  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <h1 className="case-title">{lawyers ? "Lawyers" : "Other people"}</h1>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          {lawyers ? "Add lawyer" : "Add person"}
        </Button>
      </div>
      <p className="case-sub">
        {lawyers
          ? "Lawyers and agents, who they act for, and their firm. When counsel changes, set the date they stopped acting; the history is kept."
          : "Witnesses, experts, custodians, professionals and people only mentioned. Parties to the claim are under Parties."}
      </p>
      {loading && <Skeleton active />}
      {!loading && list.length === 0 && <p className="case-missing">{lawyers ? "No lawyers recorded yet." : "Nobody recorded yet."}</p>}
      {current.length > 0 && (
        <PanelSection title={lawyers ? "Acting now" : "Current"} count={current.length}>
          {current.map(row)}
        </PanelSection>
      )}
      {past.length > 0 && (
        <PanelSection title={lawyers ? "No longer acting" : "Earlier"} count={past.length} defaultOpen={false}>
          {past.map(row)}
        </PanelSection>
      )}
      <AddCaseRoleModal
        code={code}
        lawyers={lawyers}
        parties={parties}
        open={adding}
        onClose={() => setAdding(false)}
        onAdded={onAdded}
      />
    </>
  );
}

function AddCaseRoleModal({
  code,
  lawyers,
  parties,
  open,
  onClose,
  onAdded,
}: {
  code: string;
  lawyers: boolean;
  parties: CaseParty[];
  open: boolean;
  onClose: () => void;
  onAdded: (id: number) => void;
}) {
  const [form] = Form.useForm<CaseRoleValues>();
  const [person, setPerson] = useState<PersonBrief | null>(null);
  const [firm, setFirm] = useState<PersonBrief | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setPerson(null);
    setFirm(null);
    setError(null);
    form.resetFields();
    form.setFieldsValue({ role: "witness", side: lawyers ? "ours" : "unknown", connection: "participant", acts_for: [] });
  }, [open, lawyers, form]);

  const add = useMutation({
    mutationFn: (v: CaseRoleValues) => {
      if (!person) throw new ApiError(400, lawyers ? "Choose or add the lawyer." : "Choose or add the person.");
      return caseRolesApi.add(code, { ...roleBody(v, lawyers, firm), party_id: person.party_id });
    },
    onSuccess: (r) => {
      onAdded(r.id);
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not add."),
  });

  return (
    <Modal
      open={open}
      title={lawyers ? "Add lawyer" : "Add person"}
      okText="Add"
      onOk={() => form.submit()}
      onCancel={onClose}
      confirmLoading={add.isPending}
      destroyOnHidden
      width={560}
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <CaseRoleForm
        form={form}
        caseCode={code}
        lawyers={lawyers}
        parties={parties}
        person={{ value: person, onChange: setPerson }}
        firm={firm}
        onFirm={setFirm}
        onFinish={(v) => add.mutate(v)}
        formName="case-role-add"
      />
    </Modal>
  );
}
