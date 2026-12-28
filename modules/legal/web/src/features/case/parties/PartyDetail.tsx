import { DeleteOutlined, PlusOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { PickProp, TextProp } from "@caseorg/core-web/features/things/editProps";
import { NameMark } from "@caseorg/core-web/features/things/ItemTable";
import { PanelWho } from "@caseorg/core-web/features/things/PanelWho";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button } from "antd";
import { useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PersonDetails } from "@caseorg/ui/people/PersonDetails";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { RoleChip } from "../../people/RoleChip";
import { refreshCase } from "../refresh";
import {
  KIND_OPTIONS, ROLE_OPTIONS, SIDE_OPTIONS, STATUS_LABEL, partiesApi, type CaseParty, type PartyKind, type PartyStatus,
} from "./api";
import { PartyLawyers, PartyOrder } from "./PartyExtras";

const STATUS_CHOICES = (["proposed", "named", "added"] as const).map((s) => ({ value: s as PartyStatus, label: STATUS_LABEL[s] }));

export function PartyStatusChip({ party: p }: { party: Pick<CaseParty, "status"> }) {
  return <StatusChip tone={p.status === "named" || p.status === "added" ? "ok" : "neutral"}>{STATUS_LABEL[p.status]}</StatusChip>;
}

/**
 * The details panel of one party, in tabs: Party (edited in place; name, kind and general notes follow the person to
 * other cases), Contact, and Other cases. Removing the party is under ⋯.
 */
export function usePartyPanel({ code, party: p, parties, onAddRole, onAddPerson, onGone, onSelect }: {
  code: string;
  party: CaseParty | undefined;
  /** Everyone in the case, for ordering within the role. */
  parties: CaseParty[];
  onAddRole: (party: CaseParty) => void;
  /** Make someone a party (from Linked people), with the Add party form filled in. */
  onAddPerson: (person: { party_id: number; name: string; kind: PartyKind }) => void;
  onGone: () => void;
  onSelect: (id: number) => void;
}): SidePanel | null {
  const [tab, setTab] = useState("party");
  const queryClient = useQueryClient();
  const { message, modal } = AntApp.useApp();
  // A party's name, role, side or status shows in groups, claims, relief, applications and the register too.
  const refresh = () => refreshCase(queryClient, code, "parties");
  const failed = (err: unknown) => message.error(err instanceof ApiError ? err.message : "Could not save.");
  const remove = useMutation({
    mutationFn: (gone: CaseParty) => partiesApi.remove(code, gone.id),
    onSuccess: async (res, gone) => {
      await refresh();
      message.success(res.result === "deleted" ? `${gone.name} taken out of the case` : `${gone.name} marked as removed`);
      if (res.result === "deleted") onGone();
    },
    onError: failed,
  });
  const restore = useMutation({ mutationFn: (id: number) => partiesApi.restore(code, id), onSuccess: refresh, onError: failed });
  if (!p) return null;
  const removed = p.status === "removed";

  return {
    title: "Party",
    label: "Party details",
    activeTab: tab,
    onTabChange: setTab,
    menu: [
      { key: "role", label: "Add another role", icon: <PlusOutlined />, onSelect: () => onAddRole(p) },
      { type: "divider" },
      removed ? { key: "restore", label: "Restore to the case", icon: <UndoOutlined />, onSelect: () => restore.mutate(p.id) } : {
        key: "remove", label: "Remove from case…", icon: <DeleteOutlined />, danger: true,
        onSelect: () => modal.confirm({
          title: `Remove ${p.name} from this case?`,
          content: p.references.length
            ? "Other records refer to this party, so it is kept and marked Removed."
            : "Nothing refers to this party, so it is taken out of the case. The person stays in your records.",
          okText: "Remove", okButtonProps: { danger: true }, onOk: () => remove.mutateAsync(p),
        }),
      },
    ],
    tabs: [
      {
        key: "party", label: "Party", children: (
          <Party key={p.id} code={code} party={p} parties={parties} refresh={refresh} onAddRole={() => onAddRole(p)} onSelect={onSelect}
            restoring={restore.isPending} onRestore={() => restore.mutate(p.id)} />
        ),
      },
      {
        key: "contact", label: "Contact", children: (
          <PersonDetails key={p.id} partyId={p.party_id} caseCode={code} name={p.name}
            partyIds={new Set(parties.filter((x) => x.status !== "removed").map((x) => x.party_id))}
            onMakeParty={(b) => onAddPerson({ party_id: b.party_id, name: b.name, kind: b.kind as PartyKind })} />
        ),
      },
      {
        key: "cases", name: "Other cases", label: `Other cases${p.other_cases.length ? ` ${p.other_cases.length}` : ""}`,
        children: p.other_cases.length === 0 ? <p className="panel-hint">Not a party in another case.</p> : (
          <ul className="case-lines panel-pad">
            {p.other_cases.map((c) => (
              <li key={`${c.code}-${c.role_label}`}>
                <RefLink to={`/c/${c.code}/case/parties`}>{c.label}</RefLink><span className="muted"> · {c.role_label}</span>
              </li>
            ))}
          </ul>
        ),
      },
    ],
  };
}

function Party({ code, party: p, parties, refresh, onAddRole, onSelect, restoring, onRestore }: {
  code: string;
  party: CaseParty;
  parties: CaseParty[];
  refresh: () => Promise<unknown>;
  onAddRole: () => void;
  onSelect: (id: number) => void;
  restoring: boolean;
  onRestore: () => void;
}) {
  const save = useMutation({ mutationFn: (change: Partial<CaseParty>) => partiesApi.update(code, p.id, change), onSuccess: refresh });
  const removed = p.status === "removed";
  const refCount = p.references.reduce((n, r) => n + r.count, 0);
  return (
    <>
      <PanelWho mark={<NameMark name={p.name} square={p.kind === "organization"} />}
        name={<>{p.name} <RecordLinks code={code} source={`person:${p.party_id}`} /></>}
        chips={<><RoleChip role="party" label={p.role_label} side={p.side} /><PartyStatusChip party={p} /></>}>
        {removed && (
          <p className="case-order">
            Removed{p.removed_on && ` on ${formatDate(p.removed_on)}`}. Kept because other records refer to this party.
            <Button size="small" loading={restoring} onClick={onRestore}>Restore to the case</Button>
          </p>
        )}
        {save.isError && <Alert type="error" showIcon title={save.error instanceof ApiError ? save.error.message : "Could not save."} />}
      </PanelWho>

      <PanelSection title="Details">
        <PropertyList>
          <TextProp label="Name" value={p.name} empty="Add the name" required maxLength={200}
            note={p.other_cases.length ? "Changes the name in every case." : undefined} onSave={(name) => save.mutateAsync({ name })} />
          <TextProp label="Short name" value={p.short_name_raw} empty="Add a short name" maxLength={60}
            onSave={(short_name) => save.mutateAsync({ short_name })} />
          <PickProp<string> label="Kind" value={p.kind} options={KIND_OPTIONS} onSave={(kind) => save.mutate({ kind: kind as PartyKind })} />
          <PickProp<string> label="Role" value={p.role} shown={p.role_label} options={ROLE_OPTIONS.map(({ value, label }) => ({ value, label }))}
            onSave={(role) => save.mutate({ role })} />
          <PickProp<string> label="Side" value={p.side} options={SIDE_OPTIONS} onSave={(side) => save.mutate({ side: side as CaseParty["side"] })} />
          <PickProp<PartyStatus> label="Status" value={p.status} shown={STATUS_LABEL[p.status]} options={STATUS_CHOICES} readOnly={removed}
            note={removed ? "Restore the party to change this." : p.status === "proposed" ? "Until a filed pleading names them." : undefined}
            onSave={(status) => save.mutate({ status })} />
          <TextProp label="Added on" date value={p.added_on ?? ""} show={formatDate(p.added_on)} empty="Add a date"
            onSave={(d) => save.mutateAsync({ added_on: d || null })} />
          <TextProp label="Representative" value={p.representative} empty="Add, e.g. a guardian" maxLength={200}
            onSave={(representative) => save.mutateAsync({ representative })} />
          <TextProp label="Notes" name="Notes for this case" area value={p.notes} empty="Add a note for this case"
            onSave={(notes) => save.mutateAsync({ notes })} />
          <TextProp label="General notes" area value={p.party_notes} empty="Add a note" note="Follow them to other cases."
            onSave={(party_notes) => save.mutateAsync({ party_notes })} />
        </PropertyList>
      </PanelSection>

      <PartyLawyers code={code} partyId={p.id} />
      <PartyOrder code={code} party={p} parties={parties} />

      <PanelSection title="Where this party is used" count={refCount}>
        {p.references.length === 0 ? <p className="muted">Nothing refers to this party yet.</p> : (
          <ul className="case-lines">
            {p.references.map((r) => {
              const words = <><span className="num">{r.count}</span> {r.label}</>;
              const to = refHref(code, p.id, r.model);
              return <li key={r.model}>{to ? <RefLink to={to}>{words}</RefLink> : words}</li>;
            })}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="Roles in this case" count={p.other_roles.length + 1}>
        <PropertyList>
          <Prop label={p.role_label}>{STATUS_LABEL[p.status]} · this entry</Prop>
          {p.other_roles.map((r) => (
            <Prop key={r.id} label={r.role_label}>
              <Button type="link" size="small" className="case-gap-action" onClick={() => onSelect(r.id)}>{STATUS_LABEL[r.status]} · open</Button>
            </Prop>
          ))}
        </PropertyList>
        <Button size="small" className="case-after" onClick={onAddRole}>Add another role</Button>
      </PanelSection>
    </>
  );
}

/** Where a kind of reference is listed, so these rows open it. Unknown kinds stay plain text. */
function refHref(code: string, partyId: number, model: string): string | null {
  const c = `/c/${encodeURIComponent(code)}`;
  const app = model.split(".")[0];
  if (model === "register.DocumentFamily") return `${c}/documents?party=${partyId}`;
  if (model === "people.CaseRole") return `${c}/case/lawyers`;
  if (app === "relief") return `${c}/case/relief`;
  if (app === "applications") return `${c}/applications`;
  if (model === "cases.ClaimParty" || model === "cases.Position" || model === "cases.ClaimIssue") return `${c}/claims`;
  if (model === "intake.PleadingDraftParty") return `${c}/case`;
  return null;
}
