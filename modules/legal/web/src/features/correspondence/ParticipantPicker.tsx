import { PlusOutlined } from "@caseorg/ui/icons";
import { Button, Input, Select, Space } from "antd";
import { useMemo, useState } from "react";
import { partyGroupLabel } from "@caseorg/ui/parties/selection";
import type { ParticipantRef, RecipientDirectory } from "./api";
import "./letters.css";

const CUSTOM_PREFIX = "custom:";

function keyOf(p: ParticipantRef): string {
  if (p.kind === "custom") return `${CUSTOM_PREFIX}${p.name ?? ""}|${p.email ?? ""}`;
  return `${p.kind}:${p.id}`;
}

/**
 * Multi-select picker for From / To / Cc correspondence participants.
 * Supports collective party groups (e.g. "Defendants", "Plaintiffs"),
 * individual parties, lawyers/witnesses/third parties (CaseRole), and
 * quick ad-hoc external contacts.
 */
export function ParticipantPicker({
  directory,
  value,
  onChange,
  placeholder,
  label,
}: {
  directory?: RecipientDirectory;
  value: ParticipantRef[];
  onChange: (next: ParticipantRef[]) => void;
  placeholder: string;
  label: string;
}) {
  const [customOpen, setCustomOpen] = useState(false);
  const [customName, setCustomName] = useState("");
  const [customRole, setCustomRole] = useState("");
  const [customEmail, setCustomEmail] = useState("");

  const { groups, byKey } = useMemo(() => {
    const map = new Map<string, ParticipantRef>();
    const optGroups: { label: string; options: { value: string; label: string }[] }[] = [];

    if (directory?.groups.length) {
      optGroups.push({
        label: "Party groups (collective)",
        options: directory.groups.map((g) => {
          const ref: ParticipantRef = {
            kind: "group",
            id: g.id,
            name: g.name,
            role_label: "Group",
          };
          const k = keyOf(ref);
          map.set(k, ref);
          return { value: k, label: `${partyGroupLabel(g)} (${g.member_count})` };
        }),
      });
    }

    if (directory?.parties.length) {
      optGroups.push({
        label: "Parties",
        options: directory.parties.map((p) => {
          const ref: ParticipantRef = {
            kind: "party",
            id: p.id,
            name: p.name,
            role_label: p.role_label,
            email: p.email,
            address: p.address,
          };
          const k = keyOf(ref);
          map.set(k, ref);
          return { value: k, label: `${p.name} (${p.role_label})` };
        }),
      });
    }

    if (directory?.people.length) {
      optGroups.push({
        label: "Lawyers, witnesses & third parties",
        options: directory.people.map((r) => {
          const ref: ParticipantRef = {
            kind: "person",
            id: r.id,
            name: r.name,
            role_label: r.role_label,
            email: r.email,
            address: r.address,
          };
          const k = keyOf(ref);
          map.set(k, ref);
          return { value: k, label: `${r.name} (${r.role_label})` };
        }),
      });
    }

    for (const p of value) {
      const k = keyOf(p);
      if (!map.has(k)) map.set(k, p);
    }

    return { groups: optGroups, byKey: map };
  }, [directory, value]);

  const selectedKeys = value.map(keyOf);

  function handleSelectChange(keys: string[]) {
    const next: ParticipantRef[] = [];
    for (const k of keys) {
      const found = byKey.get(k);
      if (found) next.push(found);
    }
    onChange(next);
  }

  function addCustom() {
    const name = customName.trim();
    if (!name) return;
    const ref: ParticipantRef = {
      kind: "custom",
      name,
      role_label: customRole.trim(),
      email: customEmail.trim(),
    };
    const exists = value.some((v) => keyOf(v) === keyOf(ref));
    if (!exists) onChange([...value, ref]);
    setCustomName("");
    setCustomRole("");
    setCustomEmail("");
    setCustomOpen(false);
  }

  return (
    <div className="letter-picker">
      <div className="letter-picker-row">
        <Select
          mode="multiple"
          showSearch
          allowClear
          aria-label={label}
          placeholder={placeholder}
          value={selectedKeys}
          options={groups}
          optionFilterProp="label"
          onChange={handleSelectChange}
          tagRender={({ value: tagVal, closable, onClose }) => {
            const p = byKey.get(String(tagVal));
            const group = p?.kind === "group" ? directory?.groups.find((item) => item.id === p.id) : undefined;
            const text = group ? partyGroupLabel(group) : p
              ? p.role_label && p.kind !== "group"
                ? `${p.name} (${p.role_label})`
                : p.name || String(tagVal)
              : String(tagVal);
            return (
              <span className={`chip chip--${p?.kind === "custom" ? "thing" : "person"}`}>
                {text}
                {closable && (
                  <button type="button" className="letter-chip-x" aria-label={`Remove ${text}`}
                    onMouseDown={(e) => e.stopPropagation()} onClick={onClose}>×</button>
                )}
              </span>
            );
          }}
        />
        <Button
          size="small"
          icon={<PlusOutlined />}
          onClick={() => setCustomOpen((o) => !o)}
          title="Add external person or organization not yet in People"
        >
          Other
        </Button>
      </div>
      {customOpen && (
        <Space.Compact size="small" block>
          <Input
            placeholder="Participant name"
            value={customName}
            onChange={(e) => setCustomName(e.target.value)}
          />
          <Input
            placeholder="Role (optional)"
            value={customRole}
            onChange={(e) => setCustomRole(e.target.value)}
          />
          <Input
            placeholder="Email (optional)"
            value={customEmail}
            onChange={(e) => setCustomEmail(e.target.value)}
          />
          <Button type="primary" onClick={addCustom} disabled={!customName.trim()}>
            Add
          </Button>
        </Space.Compact>
      )}
    </div>
  );
}
