import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Form, Popconfirm, Typography } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import type { PersonBrief } from "@caseorg/ui/people/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { CaseParty } from "../parties/api";
import { caseRolesApi, type CaseRole } from "./api";
import { CaseRoleForm, roleBody, type CaseRoleValues } from "./CaseRoleForm";

/** Right panel for a lawyer or other person: their role in this case, then their contact details. */
export function CaseRoleDetail({
  code,
  role: r,
  lawyers,
  parties,
  onGone,
}: {
  code: string;
  role: CaseRole;
  lawyers: boolean;
  parties: CaseParty[];
  onGone: () => void;
}) {
  const [form] = Form.useForm<CaseRoleValues>();
  const [firm, setFirm] = useState<PersonBrief | null>(r.firm);
  const [error, setError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const { message } = AntApp.useApp();

  useEffect(() => {
    setFirm(r.firm);
    setError(null);
    form.setFieldsValue({
      role: r.role,
      title: r.title,
      side: r.side,
      connection: r.connection,
      status: r.status,
      acts_for: r.acts_for.map((a) => a.id),
      valid_from: r.valid_from ?? "",
      valid_to: r.valid_to ?? "",
      note: r.note,
    });
  }, [r, form]);

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["case-roles", code] }),
      queryClient.invalidateQueries({ queryKey: ["case-parties", code] }),
    ]);
  const save = useMutation({
    mutationFn: (v: CaseRoleValues) => caseRolesApi.update(code, r.id, roleBody(v, lawyers, firm)),
    onSuccess: async () => {
      setError(null);
      await refresh();
      message.success("Saved");
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });
  const remove = useMutation({
    mutationFn: () => caseRolesApi.remove(code, r.id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not delete."),
  });

  return (
    <div>
      <div className="case-detail">
        <Typography.Title level={5} style={{ margin: "4px 0 0" }}>
          {r.person.name}
        </Typography.Title>
        <Typography.Text type="secondary">
          {r.role_label}
          {r.title ? ` · ${r.title}` : ""}
          {r.is_current ? "" : ` · until ${r.valid_to}`}
        </Typography.Text>
        {error && <Alert type="error" showIcon message={error} style={{ margin: "8px 0" }} />}
      </div>
      <PanelSection title="In this case">
        <CaseRoleForm form={form} caseCode={code} lawyers={lawyers} parties={parties} firm={firm} onFirm={setFirm} onFinish={(v) => save.mutate(v)} />
        <Button type="primary" size="small" loading={save.isPending} onClick={() => form.submit()}>
          Save
        </Button>
      </PanelSection>
      <PersonDetails partyId={r.person.party_id} caseCode={code} name={r.person.name} />
      <PanelSection title="Take off this case">
        <p className="case-missing" style={{ marginTop: 0 }}>
          {lawyers
            ? "If they stopped acting, set the date above instead, so the history is kept."
            : "Deletes this entry only; the person and their details stay in your records."}
        </p>
        <Popconfirm title={`Delete ${r.person.name}'s entry in this case?`} okText="Delete" onConfirm={() => remove.mutate()}>
          <Button size="small" danger loading={remove.isPending}>
            Delete entry
          </Button>
        </Popconfirm>
      </PanelSection>
    </div>
  );
}
