import { DeleteOutlined, UserOutlined } from "@caseorg/ui/icons";
import { BoxProp, PickProp, TextProp } from "@caseorg/core-web/features/things/editProps";
import { NameMark } from "@caseorg/core-web/features/things/ItemTable";
import { PanelWho } from "@caseorg/core-web/features/things/PanelWho";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button } from "antd";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import { PersonPicker } from "@caseorg/ui/people/PersonPicker";
import type { PersonBrief } from "@caseorg/ui/people/api";
import { PanelSection, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RoleChip } from "../../people/RoleChip";
import { SpeaksTo, Statements } from "../../people/SpeaksTo";
import { WhyTheyMatter } from "../../people/WhyTheyMatter";
import type { CaseParty } from "../parties/api";
import { caseRolesApi, CONNECTION_OPTIONS, OTHER_ROLE_OPTIONS, ROLE_SIDE_OPTIONS, type CaseRole, type CaseRoleInput } from "./api";

/** The details panel of a lawyer or another person: their role in this case, edited in place, then their contact details. */
export function useCaseRolePanel({ code, role: r, lawyers, parties, onGone }: {
  code: string;
  role: CaseRole | undefined;
  lawyers: boolean;
  parties: CaseParty[];
  onGone: () => void;
}): SidePanel | null {
  const queryClient = useQueryClient();
  const { message, modal } = AntApp.useApp();
  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["case-roles", code] }),
      queryClient.invalidateQueries({ queryKey: ["case-parties", code] }),
    ]);
  const remove = useMutation({
    mutationFn: (id: number) => caseRolesApi.remove(code, id),
    onSuccess: async () => {
      await refresh();
      onGone();
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Could not delete."),
  });
  if (!r) return null;
  return {
    title: lawyers ? "Lawyer" : "Person",
    label: lawyers ? "Lawyer details" : "Person details",
    menu: [{
      key: "delete", label: "Delete entry…", icon: <DeleteOutlined />, danger: true,
      onSelect: () => modal.confirm({
        title: `Delete ${r.person.name}'s entry in this case?`,
        content: lawyers
          ? "If they stopped acting, set that date instead, so the history is kept."
          : "Deletes this entry only; the person and their details stay in your records.",
        okText: "Delete", okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(r.id),
      }),
    }],
    content: (
      <>
        <RoleInCase key={r.id} code={code} role={r} lawyers={lawyers} parties={parties} refresh={refresh} />
        <PersonDetails key={`p${r.person.party_id}`} partyId={r.person.party_id} caseCode={code} name={r.person.name} />
      </>
    ),
  };
}

function RoleInCase({ code, role: r, lawyers, parties, refresh }: {
  code: string;
  role: CaseRole;
  lawyers: boolean;
  parties: CaseParty[];
  refresh: () => Promise<unknown>;
}) {
  const navigate = useNavigate();
  const save = useMutation({ mutationFn: (change: CaseRoleInput) => caseRolesApi.update(code, r.id, change), onSuccess: refresh });
  const set = (change: CaseRoleInput) => save.mutateAsync(change);
  return (
    <>
      <PanelWho mark={<NameMark name={r.person.name} square={r.person.kind === "organization"} />} name={r.person.name}
        sub={(lawyers ? [r.title, r.firm?.name] : [r.title]).filter(Boolean).join(" · ") || undefined}
        chips={<>
          {!lawyers && <RoleChip role={r.role} label={r.role_label} />}
          {r.is_current ? lawyers && <StatusChip tone="ok">Acting now</StatusChip>
            : <StatusChip>{lawyers ? "No longer acting" : "Earlier"}{r.valid_to ? `, until ${formatDate(r.valid_to)}` : ""}</StatusChip>}
        </>}>
        <div>
          <Button icon={<UserOutlined aria-hidden />} onClick={() => navigate(`/c/${encodeURIComponent(code)}/people?person=${r.person.party_id}`)}>Open in People</Button>
        </div>
        {save.isError && <Alert type="error" showIcon title={save.error instanceof ApiError ? save.error.message : "Could not save."} />}
      </PanelWho>
      {!lawyers && (
        <>
          <WhyTheyMatter code={code} partyId={r.person.party_id} />
          <SpeaksTo code={code} partyId={r.person.party_id} name={r.person.name} organization={r.person.kind === "organization"} />
          <Statements code={code} partyId={r.person.party_id} name={r.person.name} />
        </>
      )}
      <PanelSection title="In this case">
        <PropertyList>
          {!lawyers && <PickProp<string> label="Role" name="Role in the case" value={r.role} shown={r.role_label} options={OTHER_ROLE_OPTIONS} onSave={(role) => save.mutate({ role })} />}
          {lawyers && (
            <BoxProp<number[]> label="Acts for" empty="Choose who they act for" initial={r.acts_for.map((a) => a.id)}
              value={r.acts_for.length ? r.acts_for.map((a) => a.name).join(", ") : undefined} onSave={(acts_for) => set({ acts_for })}
              edit={(ids, change) => (parties.some((p) => p.status !== "removed")
                ? <PartyIdsSelect label="Acts for" parties={parties} value={ids} onChange={change} />
                : <span className="muted">Add the parties first, then choose who this lawyer acts for.</span>)} />
          )}
          <TextProp label={lawyers ? "Title" : "Description"} value={r.title} empty={lawyers ? "Add a title" : "Add what they are"} maxLength={120}
            onSave={(title) => set({ title })} />
          {lawyers && (
            <BoxProp<PersonBrief | null> label="Firm" value={r.firm?.name} empty="Add a firm" initial={r.firm}
              edit={(firm, change) => <PersonPicker caseCode={code} value={firm} onChange={change} kind="organization" placeholder="Type the firm's name" />}
              onSave={(firm) => set({ firm_id: firm?.party_id ?? null })} />
          )}
          <PickProp<string> label="Side" value={r.side} options={ROLE_SIDE_OPTIONS} onSave={(side) => save.mutate({ side: side as CaseRole["side"] })} />
          {!lawyers && <PickProp<string> label="Connection" value={r.connection} options={CONNECTION_OPTIONS} onSave={(c) => save.mutate({ connection: c as CaseRole["connection"] })} />}
          <TextProp label={lawyers ? "Acting from" : "From"} date value={r.valid_from ?? ""} show={formatDate(r.valid_from)} empty="Add a date"
            onSave={(d) => set({ valid_from: d || null })} />
          <TextProp label={lawyers ? "Stopped acting" : "Until"} date value={r.valid_to ?? ""} show={formatDate(r.valid_to)} empty="Add a date"
            onSave={(d) => set({ valid_to: d || null })} />
          <TextProp label="Notes" name="Notes for this case" area value={r.note} empty="Add a note" onSave={(note) => set({ note })} />
        </PropertyList>
      </PanelSection>
    </>
  );
}
