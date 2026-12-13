import { Select } from "antd";
import type { PartySelection } from "./api";
import { type PartyGroupOption, type PartyOption, rankPartyRole } from "./PartySelect";
import { mergePartyIds, partyGroupLabel, PARTY_SIDE_NAMES } from "./selection";

export const EMPTY_PARTY_SELECTION: PartySelection = { party_ids: [], group_ids: [] };

interface Choice {
  value: string;
  label: string;
  search: string;
}

function partyOptions(parties: PartyOption[], selected: number[], includeRemoved = false) {
  const byRole = new Map<string, { label: string; options: Choice[] }>();
  const ordered = parties
    .filter((party) => includeRemoved || party.status !== "removed" || selected.includes(party.id))
    .sort((a, b) => rankPartyRole(a.role) - rankPartyRole(b.role) || a.name.localeCompare(b.name));
  for (const party of ordered) {
    const key = party.role ?? "";
    const role = byRole.get(key) ?? { label: party.role_label || "Other people", options: [] };
    const status = ["removed", "proposed"].includes(party.status ?? "") ? ` (${party.status})` : "";
    role.options.push({
      value: `party:${party.id}`,
      label: `${party.name}${status}`,
      search: `${party.name} ${party.short_name ?? ""} ${party.role_label ?? ""}`.toLowerCase(),
    });
    byRole.set(key, role);
  }
  return [...byRole.values()];
}

/** Save collective groups and individually selected parties as distinct choices. */
export function PartySelectionSelect({
  parties,
  groups,
  value,
  onChange,
  label,
  placeholder = "Choose parties or groups",
  includeRemoved,
  id,
  size,
}: {
  parties: PartyOption[];
  groups: PartyGroupOption[];
  value: PartySelection;
  onChange: (value: PartySelection) => void;
  label: string;
  placeholder?: string;
  includeRemoved?: boolean;
  id?: string;
  size?: "small" | "middle" | "large";
}) {
  const groupChoices = groups.map((group) => {
    const name = partyGroupLabel(group);
    const count = group.member_count ?? group.member_ids?.length;
    return {
      value: `group:${group.id}`,
      label: count === undefined ? name : `${name} (${count})`,
      search: name.toLowerCase(),
    };
  });
  const options = partyOptions(parties, value.party_ids, includeRemoved);
  if (groupChoices.length) options.unshift({ label: "Party groups", options: groupChoices });

  return (
    <Select<string[]>
      id={id}
      size={size}
      style={{ width: "100%" }}
      aria-label={label}
      placeholder={placeholder}
      mode="multiple"
      allowClear
      showSearch={{ optionFilterProp: "search" }}
      options={options}
      value={[
        ...value.group_ids.map((id) => `group:${id}`),
        ...value.party_ids.map((id) => `party:${id}`),
      ]}
      onChange={(keys) => onChange({
        party_ids: keys.filter((key) => key.startsWith("party:")).map((key) => Number(key.slice(6))),
        group_ids: keys.filter((key) => key.startsWith("group:")).map((key) => Number(key.slice(6))),
      })}
    />
  );
}

/** Select a set of people as it exists now, e.g. for a service record. */
export function PartyIdsSelect({
  parties,
  value = [],
  onChange,
  id,
  label,
  placeholder = "Choose parties",
}: {
  parties: PartyOption[];
  value?: number[];
  onChange?: (ids: number[]) => void;
  id?: string;
  label?: string;
  placeholder?: string;
}) {
  const bulk = new Map<string, number[]>();
  const roleOptions: Choice[] = [];
  for (const [role, name] of Object.entries(PARTY_SIDE_NAMES)) {
    const ids = parties.filter((party) => party.role === role && party.status !== "removed").map((party) => party.id);
    if (!ids.length) continue;
    const key = `role:${role}`;
    bulk.set(key, ids);
    const label = partyGroupLabel({ name, kind: "role" });
    roleOptions.push({ value: key, label, search: label.toLowerCase() });
  }
  const options = partyOptions(parties, value);
  if (roleOptions.length) options.unshift({ label: "Select a whole side", options: roleOptions });

  return (
    <Select<string[]>
      id={id}
      style={{ width: "100%" }}
      aria-label={label}
      placeholder={placeholder}
      mode="multiple"
      allowClear
      showSearch={{ optionFilterProp: "search" }}
      options={options}
      value={value.map((id) => `party:${id}`)}
      onChange={(keys) => {
        const individual = keys.filter((key) => key.startsWith("party:")).map((key) => Number(key.slice(6)));
        const members = keys.flatMap((key) => bulk.get(key) ?? []);
        onChange?.(mergePartyIds(individual, members));
      }}
    />
  );
}
