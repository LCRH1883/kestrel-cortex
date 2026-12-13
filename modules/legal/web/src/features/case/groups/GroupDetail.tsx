import { useMutation, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, App as AntApp, Button, Form, Popconfirm, Typography } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { groupsApi, type PartyGroupRow } from "@caseorg/ui/parties/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { CaseParty } from "../parties/api";
import { GroupForm, groupBody, type GroupValues } from "./GroupForm";

/** Right panel for a group: its details and members; custom groups can be changed or deleted. */
export function GroupDetail({
  code,
  group: g,
  groups,
  parties,
  onGone,
}: {
  code: string;
  group: PartyGroupRow;
  groups: PartyGroupRow[];
  parties: CaseParty[];
  onGone: () => void;
}) {
  const [form] = Form.useForm<GroupValues>();
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const isRole = g.kind === "role";

  useEffect(() => {
    setError(null);
    form.setFieldsValue({
      name: g.name,
      defined_term: g.defined_term,
      parent_id: g.parent_id,
      member_ids: g.member_ids,
      notes: g.notes,
    });
  }, [g, form]);

  // Members decide who a claim, relief item or application covers.
  const refresh = () => refreshCase(qc, code, "parties");
  const save = useMutation({
    mutationFn: (v: GroupValues) => groupsApi.update(code, g.id, groupBody(v, isRole)),
    onSuccess: async () => {
      setError(null);
      await refresh();
      message.success("Saved");
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save."),
  });
  const remove = useMutation({
    mutationFn: () => groupsApi.remove(code, g.id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not delete."),
  });
  const members = parties.filter((p) => g.member_ids.includes(p.id));

  return (
    <div>
      <div className="case-detail">
        <Typography.Title level={5} style={{ margin: "4px 0 0" }}>
          {g.name}
        </Typography.Title>
        <Typography.Text type="secondary">
          {isRole ? "Everyone in the role" : "Group"} · {members.length} {members.length === 1 ? "member" : "members"}
        </Typography.Text>
        {error && <Alert type="error" showIcon message={error} style={{ margin: "8px 0" }} />}
      </div>
      <PanelSection title="Details">
        <GroupForm form={form} formName="group-detail" group={g} groups={groups} parties={parties} onFinish={(v) => save.mutate(v)} />
        <Button type="primary" size="small" loading={save.isPending} onClick={() => form.submit()}>
          Save
        </Button>
      </PanelSection>
      {isRole && (
        <PanelSection title="Members" count={members.length}>
          <p className="case-missing" style={{ marginTop: 0 }}>
            Follows the parties' roles: a party given this role joins, and a removed party leaves.
          </p>
          <ul className="case-plain-list">
            {members.map((p) => (
              <li key={p.id}>{p.name}</li>
            ))}
          </ul>
        </PanelSection>
      )}
      {!isRole && (
        <PanelSection title="Delete group">
          <p className="case-missing" style={{ marginTop: 0 }}>
            {g.used_by
              ? "Claims or relief choose this group. Choose other parties there before deleting it."
              : "Deletes the group only; its members stay in the case."}
          </p>
          <Popconfirm title={`Delete ${g.name}?`} okText="Delete" onConfirm={() => remove.mutate()} disabled={g.used_by > 0}>
            <Button size="small" danger loading={remove.isPending} disabled={g.used_by > 0}>
              Delete group
            </Button>
          </Popconfirm>
        </PanelSection>
      )}
    </div>
  );
}
