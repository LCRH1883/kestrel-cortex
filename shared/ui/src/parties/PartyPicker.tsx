import { PlusOutlined } from "@ant-design/icons";
import { Button, Checkbox } from "antd";
import { useMemo, useState } from "react";
import type { ProceedingParty } from "@caseorg/api-client/api";
import type { PartyGroupRow, PartySelection } from "./api";
import { partyGroupLabel } from "./selection";
import "./parties.css";

/**
 * Choose parties for one side of something (a claim, a remedy…): whole groups or parties on their own.
 *
 * - Ticking a group header chooses the group itself, so anyone who joins it later is included.
 * - Ticking names chooses each party on its own. When every member of a group ends up ticked one by
 *   one, the picker asks once whether to choose the group instead, because the two mean different things.
 * - A partly filled header means some of its members are chosen on their own.
 */
export function PartyPicker({
  groups,
  parties,
  value,
  onChange,
  label,
  onAddParty,
}: {
  groups: PartyGroupRow[];
  parties: ProceedingParty[];
  value: PartySelection;
  onChange: (v: PartySelection) => void;
  /** Read out by screen readers, e.g. "Brought by". */
  label: string;
  onAddParty?: () => void;
}) {
  const [declined, setDeclined] = useState<Set<number>>(new Set());
  const byId = useMemo(() => new Map(parties.map((p) => [p.id, p])), [parties]);
  const active = (ids: number[]) => ids.filter((id) => byId.get(id) && byId.get(id)!.status !== "removed");
  const groupById = useMemo(() => new Map(groups.map((g) => [g.id, g])), [groups]);
  const children = useMemo(() => {
    const m = new Map<number | null, PartyGroupRow[]>();
    for (const g of groups) {
      const parent = g.parent_id !== null && groupById.has(g.parent_id) ? g.parent_id : null;
      m.set(parent, [...(m.get(parent) ?? []), g]);
    }
    return m;
  }, [groups, groupById]);

  const chosenGroups = new Set(value.group_ids);
  const chosenParties = new Set(value.party_ids);
  // Parties covered because a chosen group includes them: party id → group name.
  const coveredBy = new Map<number, string>();
  for (const gid of value.group_ids) {
    const g = groupById.get(gid);
    for (const id of g ? g.member_ids : []) if (!coveredBy.has(id)) coveredBy.set(id, g!.name);
  }

  const descendants = (g: PartyGroupRow): PartyGroupRow[] =>
    (children.get(g.id) ?? []).flatMap((c) => [c, ...descendants(c)]);
  const partlyChosen = (g: PartyGroupRow) =>
    g.member_ids.some((id) => chosenParties.has(id)) || descendants(g).some((d) => chosenGroups.has(d.id));

  const toggleGroup = (g: PartyGroupRow, on: boolean) => {
    if (on) {
      // The group covers its members, so their separate ticks are no longer needed.
      const members = new Set(g.member_ids);
      onChange({ party_ids: value.party_ids.filter((id) => !members.has(id)), group_ids: [...value.group_ids, g.id] });
    } else {
      onChange({ ...value, group_ids: value.group_ids.filter((id) => id !== g.id) });
    }
  };
  const toggleParty = (id: number, on: boolean) =>
    onChange({
      ...value,
      party_ids: on ? [...value.party_ids, id] : value.party_ids.filter((x) => x !== id),
    });

  // A group whose members (two or more) are all ticked one by one: offer to choose the group instead.
  const offer = groups
    .filter((g) => !chosenGroups.has(g.id) && !declined.has(g.id))
    .map((g) => ({ g, members: active(g.member_ids) }))
    .filter(({ members }) => members.length >= 2 && members.every((id) => chosenParties.has(id)))
    .sort((a, b) => b.members.length - a.members.length)[0]?.g;

  const partyRow = (id: number, groupKey: string) => {
    const p = byId.get(id);
    if (!p || p.status === "removed") return null;
    const via = coveredBy.get(id);
    return (
      <li key={`${groupKey}-p${id}`} className="pp-party">
        <Checkbox
          checked={chosenParties.has(id) || !!via}
          disabled={!!via && !chosenParties.has(id)}
          onChange={(e) => toggleParty(id, e.target.checked)}
        >
          {p.name}
          {via && !chosenParties.has(id) && <span className="pp-muted"> · in {via}</span>}
          {p.status === "proposed" && <span className="pp-muted"> · proposed</span>}
        </Checkbox>
      </li>
    );
  };

  const groupNode = (g: PartyGroupRow) => {
    const chosen = chosenGroups.has(g.id);
    const subs = children.get(g.id) ?? [];
    const members = active(g.member_ids);
    return (
      <li key={`g${g.id}`} className="pp-group">
        <Checkbox
          checked={chosen}
          indeterminate={!chosen && partlyChosen(g)}
          onChange={(e) => toggleGroup(g, e.target.checked)}
        >
          <strong>{partyGroupLabel(g)}</strong>
          <span className="pp-muted">
            {" "}
            · {g.kind === "role" ? "everyone in the role" : "group"} · {members.length}
          </span>
        </Checkbox>
        {(members.length > 0 || subs.length > 0) && (
          <ul>
            {members.map((id) => partyRow(id, `g${g.id}`))}
            {subs.map(groupNode)}
          </ul>
        )}
      </li>
    );
  };

  const grouped = new Set(groups.flatMap((g) => g.member_ids));
  const loose = parties.filter((p) => p.status !== "removed" && !grouped.has(p.id) && p.role !== "witness");
  const summary = [
    ...value.group_ids.flatMap((id) => (groupById.has(id) ? [`${groupById.get(id)!.name} (group)`] : [])),
    ...value.party_ids.flatMap((id) => (byId.has(id) ? [byId.get(id)!.name] : [])),
  ];

  return (
    <div className="pp" role="group" aria-label={label}>
      {groups.length === 0 && loose.length === 0 ? (
        <p className="pp-muted" style={{ margin: 0 }}>
          No parties in this case yet.
        </p>
      ) : (
        <ul className="pp-tree">
          {(children.get(null) ?? []).map(groupNode)}
          {loose.map((p) => partyRow(p.id, "loose"))}
        </ul>
      )}
      {offer && (
        <div className="pp-offer" role="status">
          <span>
            Every one of {offer.name} is ticked. Choose <strong>{partyGroupLabel(offer)}</strong> as the group, so anyone added to
            it later is included, or keep these parties on their own?
          </span>
          <span className="pp-offer-actions">
            <Button size="small" type="primary" onClick={() => toggleGroup(offer, true)}>
              Choose the group
            </Button>
            <Button size="small" onClick={() => setDeclined(new Set(declined).add(offer.id))}>
              Keep on their own
            </Button>
          </span>
        </div>
      )}
      {onAddParty && (
        <Button size="small" type="link" icon={<PlusOutlined />} onClick={onAddParty} style={{ paddingLeft: 0 }}>
          Add a party…
        </Button>
      )}
      <div className="pp-summary">
        <span className="pp-muted">Chosen: </span>
        {summary.length ? summary.join(", ") : "nobody yet"}
      </div>
    </div>
  );
}
