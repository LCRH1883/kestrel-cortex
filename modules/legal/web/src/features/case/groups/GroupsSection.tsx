import { PlusOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Form, Modal, Skeleton } from "antd";
import { useEffect, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { groupsApi, type PartyGroupRow } from "@caseorg/ui/parties/api";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import type { CaseParty } from "../parties/api";
import { GroupForm, groupBody, type GroupValues } from "./GroupForm";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Custom groups in tree order (each after the group it sits inside), with their depth. */
function treeOrder(custom: PartyGroupRow[]): { g: PartyGroupRow; depth: number }[] {
  const ids = new Set(custom.map((g) => g.id));
  const out: { g: PartyGroupRow; depth: number }[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const g of custom) {
      const p = g.parent_id !== null && ids.has(g.parent_id) ? g.parent_id : null;
      if (p === parent) {
        out.push({ g, depth });
        walk(g.id, depth + 1);
      }
    }
  };
  walk(null, 0);
  return out;
}

/** Centre of the Groups section: role groups, then the groups the user made. */
export function GroupsSection({
  code,
  groups,
  loading,
  parties,
  selectedId,
  onSelect,
  onAdded,
}: {
  code: string;
  groups: PartyGroupRow[] | undefined;
  loading: boolean;
  parties: CaseParty[];
  selectedId?: number;
  onSelect: (id: number) => void;
  onAdded: (id: number) => void;
}) {
  const [adding, setAdding] = useState(false);
  const list = groups ?? [];
  const byId = new Map(list.map((g) => [g.id, g]));
  const roles = list.filter((g) => g.kind === "role");
  const custom = treeOrder(list.filter((g) => g.kind === "custom"));

  const meta = (g: PartyGroupRow) =>
    [
      g.parent_id && byId.has(g.parent_id) ? `inside ${byId.get(g.parent_id)!.name}` : null,
      g.defined_term ? `“${g.defined_term}”` : null,
      g.used_by ? `chosen ${plural(g.used_by, "time", "times")}` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  const row = (g: PartyGroupRow, depth = 0) => (
    <ListRow
      key={g.id}
      selected={g.id === selectedId}
      title={<span style={{ paddingLeft: depth * 16 }}>{g.name}</span>}
      meta={meta(g) || undefined}
      trailing={plural(g.member_ids.length, "member", "members")}
      onClick={() => onSelect(g.id)}
    />
  );

  return (
    <>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <h1 className="case-title">Groups</h1>
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setAdding(true)}>
          New group
        </Button>
      </div>
      <p className="case-sub">
        Choose a group on a claim to mean the group itself: anyone who joins it later is included, and the claim shows
        who joined after. Role groups follow the parties’ roles. Create a custom group for any other set of parties.
      </p>
      {loading && <Skeleton active />}
      {!loading && list.length === 0 && <p className="case-missing">Add parties first; their role groups appear here.</p>}
      {roles.length > 0 && (
        <PanelSection title="Everyone in a role" count={roles.length}>
          {roles.map((g) => row(g))}
        </PanelSection>
      )}
      {!loading && (
        <PanelSection title="Groups you made" count={custom.length}>
          {custom.length === 0 ? (
            <p className="case-missing" style={{ margin: "4px 0" }}>
              None yet.
            </p>
          ) : (
            custom.map(({ g, depth }) => row(g, depth))
          )}
        </PanelSection>
      )}
      <NewGroupModal code={code} groups={list} parties={parties} open={adding} onClose={() => setAdding(false)} onAdded={onAdded} />
    </>
  );
}

function NewGroupModal({
  code,
  groups,
  parties,
  open,
  onClose,
  onAdded,
}: {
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
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <GroupForm form={form} formName="group-add" groups={groups} parties={parties} onFinish={(v) => add.mutate(v)} />
    </Modal>
  );
}
