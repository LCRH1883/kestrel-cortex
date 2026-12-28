import { useMutation } from "@tanstack/react-query";
import { Alert, Form, Modal } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { groupsApi, type PartyGroupRow } from "@caseorg/ui/parties/api";
import type { CaseParty } from "../parties/api";
import { GroupForm, groupBody, type GroupValues } from "./GroupForm";

export function NewGroupModal({ code, groups, parties, open, onClose, onAdded }: {
  code: string;
  groups: PartyGroupRow[];
  parties: CaseParty[];
  open: boolean;
  onClose: () => void;
  onAdded: (id: number) => void;
}) {
  const [form] = Form.useForm<GroupValues>();
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setError(null);
    form.resetFields();
    form.setFieldsValue({ member_ids: [], parent_id: null });
  }, [open, form]);
  const add = useMutation({
    mutationFn: (v: GroupValues) => groupsApi.create(code, groupBody(v, false)),
    onSuccess: (g) => {
      onAdded(g.id);
      onClose();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not add the group."),
  });
  return (
    <Modal open={open} title="New group" okText="Add" onOk={() => form.submit()} onCancel={onClose} confirmLoading={add.isPending} destroyOnHidden>
      <p className="muted">Choose a group on a claim to mean the group itself: anyone who joins it later is included.</p>
      {error && <Alert type="error" showIcon title={error} className="case-alert" />}
      <GroupForm form={form} formName="group-add" groups={groups} parties={parties} onFinish={(v) => add.mutate(v)} />
    </Modal>
  );
}
