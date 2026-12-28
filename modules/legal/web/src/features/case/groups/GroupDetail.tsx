import { DeleteOutlined, TeamOutlined } from "@caseorg/ui/icons";
import { BoxProp, PickProp, TextProp } from "@caseorg/core-web/features/things/editProps";
import { IconMark } from "@caseorg/core-web/features/things/ItemTable";
import { PanelWho } from "@caseorg/core-web/features/things/PanelWho";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp } from "antd";
import { ApiError } from "@caseorg/api-client/api";
import { groupsApi, type GroupBody, type PartyGroupRow } from "@caseorg/ui/parties/api";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import type { CaseParty } from "../parties/api";
import { refreshCase } from "../refresh";
import { eligibleMembers, parentChoices } from "./GroupForm";

/** The details panel of a group, edited in place. Role groups follow the parties' roles; groups you made can be deleted (⋯). */
export function useGroupPanel({ code, group: g, groups, parties, onGone }: {
  code: string;
  group: PartyGroupRow | undefined;
  groups: PartyGroupRow[];
  parties: CaseParty[];
  onGone: () => void;
}): SidePanel | null {
  const qc = useQueryClient();
  const { message, modal } = AntApp.useApp();
  // Members decide who a claim, relief item or application covers.
  const refresh = () => refreshCase(qc, code, "parties");
  const remove = useMutation({
    mutationFn: (id: number) => groupsApi.remove(code, id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Could not delete."),
  });
  if (!g) return null;
  return {
    title: "Group",
    label: "Group details",
    menu: g.kind === "role" ? undefined : [{
      key: "delete", label: "Delete group…", icon: <DeleteOutlined />, danger: true, disabled: g.used_by > 0,
      reason: "Claims or relief choose this group. Choose other parties there before deleting it.",
      onSelect: () => modal.confirm({
        title: `Delete ${g.name}?`, content: "Deletes the group only; its members stay in the case.",
        okText: "Delete", okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(g.id),
      }),
    }],
    content: <Group key={g.id} code={code} group={g} groups={groups} parties={parties} refresh={refresh} />,
  };
}

function Group({ code, group: g, groups, parties, refresh }: {
  code: string;
  group: PartyGroupRow;
  groups: PartyGroupRow[];
  parties: CaseParty[];
  refresh: () => Promise<unknown>;
}) {
  const save = useMutation({ mutationFn: (body: GroupBody) => groupsApi.update(code, g.id, body), onSuccess: refresh });
  const isRole = g.kind === "role";
  const members = parties.filter((p) => g.member_ids.includes(p.id));
  const names = members.length ? (
    <ul className="case-lines">{members.map((p) => <li key={p.id}>{p.name}</li>)}</ul>
  ) : undefined;
  return (
    <>
      <PanelWho mark={<IconMark><TeamOutlined /></IconMark>} name={g.name}
        sub={`${isRole ? "Everyone in the role" : "Group"} · ${members.length} ${members.length === 1 ? "member" : "members"}`}>
        {save.isError && <Alert type="error" showIcon title={save.error instanceof ApiError ? save.error.message : "Could not save."} />}
      </PanelWho>
      <PanelSection title="Details">
        <PropertyList>
          <TextProp label="Name" value={g.name} empty="Name the group" required maxLength={200} onSave={(name) => save.mutateAsync({ name })} />
          <TextProp label="Defined term" value={g.defined_term} empty="Add the pleading's wording" maxLength={200}
            onSave={(defined_term) => save.mutateAsync({ defined_term })} />
          {!isRole && (
            <PickProp<string> label="Sits inside" value={String(g.parent_id ?? "")} onSave={(id) => save.mutate({ parent_id: id ? Number(id) : null })}
              options={[{ value: "", label: "Not inside another group" }, ...parentChoices(groups, g).map((x) => ({ value: String(x.id), label: x.name }))]} />
          )}
          {isRole ? <Prop label="Members">{names}<span className="muted">Follows the parties’ roles.</span></Prop> : (
            <BoxProp<number[]> label="Members" value={names} empty="Choose the members" initial={g.member_ids}
              edit={(ids, set) => <PartyIdsSelect label="Members" parties={eligibleMembers(parties)} value={ids} onChange={set} />}
              onSave={(member_ids) => save.mutateAsync({ member_ids })} />
          )}
          <TextProp label="Notes" area value={g.notes} empty="Add a note" onSave={(notes) => save.mutateAsync({ notes })} />
        </PropertyList>
      </PanelSection>
    </>
  );
}
