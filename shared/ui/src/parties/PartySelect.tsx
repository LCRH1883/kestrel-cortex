import { Select } from "antd";
import type { CSSProperties } from "react";

/** What PartySelect needs from a party; the case's ProceedingParty rows fit. */
export interface PartyOption {
  id: number;
  name: string;
  short_name?: string;
  role?: string;
  role_label?: string;
  status?: string;
  side?: string;
}

const ROLE_ORDER = ["plaintiff", "defendant", "plaintiff_cc", "defendant_cc", "third_party", "petitioner", "respondent", "witness"];

/**
 * Choose one party (filed by, asserted by, burden on…), listed under its role. Removed parties are left out
 * unless already chosen (or includeRemoved); proposed parties say so. Searching matches names and short names.
 * For a side of a claim, remedy or application, where groups can be chosen, use PartyPicker instead.
 */
export function PartySelect({
  parties,
  value,
  onChange,
  placeholder = "Choose a party",
  allowClear = true,
  sides,
  label,
  size,
  style,
  id,
  disabled,
  includeRemoved = false,
}: {
  parties: PartyOption[];
  /** Optional only so a Form.Item can supply them. */
  value?: number | null;
  onChange?: (id: number | null) => void;
  placeholder?: string;
  allowClear?: boolean;
  /** Only parties on these sides (e.g. ["ours"]). */
  sides?: string[];
  /** Read out by screen readers when there is no visible label. */
  label?: string;
  size?: "small" | "middle" | "large";
  style?: CSSProperties;
  id?: string;
  disabled?: boolean;
  /** List removed parties too (filters, where their earlier documents still appear). */
  includeRemoved?: boolean;
}) {
  const shown = parties.filter(
    (p) => p.id === value || ((includeRemoved || p.status !== "removed") && (!sides || !p.side || sides.includes(p.side))),
  );
  const groups = new Map<string, { label: string; options: { value: number; label: string; search: string }[] }>();
  const sorted = [...shown].sort(
    (a, b) => rankPartyRole(a.role) - rankPartyRole(b.role) || a.name.localeCompare(b.name),
  );
  for (const p of sorted) {
    const key = p.role || "other";
    if (!groups.has(key)) groups.set(key, { label: p.role_label || "Other", options: [] });
    const tags = [p.status === "proposed" ? "proposed" : "", p.status === "removed" ? "removed" : ""].filter(Boolean);
    groups.get(key)!.options.push({
      value: p.id,
      label: `${p.name}${tags.length ? ` (${tags.join(", ")})` : ""}`,
      search: `${p.name} ${p.short_name ?? ""} ${p.role_label ?? ""}`.toLowerCase(),
    });
  }
  const options = groups.size === 1 ? [...groups.values()][0].options : [...groups.values()];
  return (
    <Select<number>
      id={id}
      showSearch
      allowClear={allowClear}
      disabled={disabled}
      size={size}
      style={style}
      aria-label={label}
      placeholder={placeholder}
      value={value ?? undefined}
      onChange={(v) => onChange?.(v ?? null)}
      options={options}
      filterOption={(input, opt) => String((opt as { search?: string })?.search ?? "").includes(input.toLowerCase())}
    />
  );
}

export function rankPartyRole(role?: string): number {
  const i = ROLE_ORDER.indexOf(role ?? "");
  return i === -1 ? ROLE_ORDER.length : i;
}

/** Minimal shape for a PartyGroup (e.g. Plaintiffs, Defendants, or custom group). */
export interface PartyGroupOption {
  id: number;
  name: string;
  kind?: string;
  role?: string;
  member_ids?: number[];
  member_count?: number;
}
