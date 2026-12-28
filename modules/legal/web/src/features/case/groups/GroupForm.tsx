import { Form, Input, Select } from "antd";
import type { FormInstance } from "antd";
import type { PartyGroupRow } from "@caseorg/ui/parties/api";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import type { CaseParty } from "../parties/api";

export interface GroupValues {
  name: string;
  defined_term: string;
  parent_id: number | null;
  member_ids: number[];
  notes: string;
}

/** Groups that may hold `group`: not itself, and none of its own subgroups. */
export function parentChoices(groups: PartyGroupRow[], group?: PartyGroupRow) {
  if (!group) return groups;
  const blocked = new Set([group.id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const g of groups) {
      if (g.parent_id !== null && blocked.has(g.parent_id) && !blocked.has(g.id)) {
        blocked.add(g.id);
        grew = true;
      }
    }
  }
  return groups.filter((g) => !blocked.has(g.id));
}

/** Who can be put in a group by hand. */
export const eligibleMembers = (parties: CaseParty[]) => parties.filter((p) => p.status !== "removed" && p.role !== "witness");

/** Name, defined term, where the group sits, members and notes. Role groups only take the text fields. */
export function GroupForm({
  form,
  formName,
  group,
  groups,
  parties,
  onFinish,
}: {
  form: FormInstance<GroupValues>;
  formName: string;
  group?: PartyGroupRow;
  groups: PartyGroupRow[];
  parties: CaseParty[];
  onFinish: (v: GroupValues) => void;
}) {
  const isRole = group?.kind === "role";
  const eligible = eligibleMembers(parties);
  return (
    <Form<GroupValues> form={form} name={formName} layout="vertical" size="small" onFinish={onFinish}>
      <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true, message: "Name the group." }, { max: 200 }]}>
        <Input placeholder="Group name" />
      </Form.Item>
      <Form.Item
        name="defined_term"
        label="Defined term"
        extra="Use the wording from the pleading."
        rules={[{ max: 200 }]}
      >
        <Input />
      </Form.Item>
      {!isRole && (
        <>
          <Form.Item name="parent_id" label="Sits inside">
            <Select
              allowClear
              placeholder="Not inside another group"
              options={parentChoices(groups, group).map((g) => ({ value: g.id, label: g.name }))}
            />
          </Form.Item>
          <Form.Item name="member_ids" label="Members">
            {eligible.length === 0 ? (
              <span className="case-missing">Add parties first, then choose the members.</span>
            ) : (
              <PartyIdsSelect label="Members" parties={eligible} />
            )}
          </Form.Item>
        </>
      )}
      <Form.Item name="notes" label="Notes">
        <Input.TextArea autoSize={{ minRows: 2, maxRows: 8 }} />
      </Form.Item>
    </Form>
  );
}

export function groupBody(v: GroupValues, isRole: boolean) {
  const text = { name: v.name.trim(), defined_term: (v.defined_term ?? "").trim(), notes: v.notes ?? "" };
  return isRole ? text : { ...text, parent_id: v.parent_id ?? null, member_ids: v.member_ids ?? [] };
}
