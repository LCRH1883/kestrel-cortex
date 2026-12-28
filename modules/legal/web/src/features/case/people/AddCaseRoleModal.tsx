import { useMutation } from "@tanstack/react-query";
import { Alert, Form, Modal } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import type { PersonBrief } from "@caseorg/ui/people/api";
import type { CaseParty } from "../parties/api";
import { caseRolesApi } from "./api";
import { CaseRoleForm, roleBody, type CaseRoleValues } from "./CaseRoleForm";

export function AddCaseRoleModal({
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
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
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
