import { plural } from "./format";
import { useState } from "react";
import { Button, Checkbox, Input, Modal } from "antd";
import { TeamOutlined } from "@caseorg/ui/icons";
import type { Appearance } from "./PeopleColours";

type Identity = {
  id: number;
  name: string;
  count: number;
  owner?: boolean;
  detail?: string;
  party?: number | null;
  style?: Appearance;
};

export const personKey = (id: number, party?: number | null) => party ? `p${party}` : `s${id}`;

export function personOptions(senders: Identity[]) {
  const grouped = new Map<string, { name: string; count: number; owner: boolean; colour?: string; aliases: Set<string> }>();
  for (const { id, name, detail, party, style, count, owner } of senders) {
    const key = personKey(id, party);
    const item = grouped.get(key) ?? {
      name: style?.person || name || detail || "Unnamed sender",
      colour: style?.colour, count: 0, owner: false,
      aliases: new Set<string>(),
    };
    item.count += count;
    item.owner ||= !!(owner || style?.owner);
    if (name && name !== item.name) item.aliases.add(name);
    if (detail && detail !== item.name) item.aliases.add(detail);
    grouped.set(key, item);
  }
  return Array.from(grouped, ([value, item]) => ({
    value, label: item.name, colour: item.colour, count: item.count, detail: [
      item.owner && "Export owner", ...item.aliases, plural(item.count, "message"),
    ].filter(Boolean).join(" · "),
  })).sort((a, b) => a.label.localeCompare(b.label));
}

type Options = ReturnType<typeof personOptions>;

export function personNames(options: Options, keys: string[]) {
  const labels = new Map(options.map(o => [o.value, o.label]));
  return keys.map(key => labels.get(key) ?? "Person unavailable").join(", ");
}

export function PersonFilter({ options, value, onChange, legacySender }: {
  options: Options;
  value: string[];
  onChange: (keys: string[]) => void;
  legacySender?: string;
}) {
  const [pending, setPending] = useState<string[]>();
  const [search, setSearch] = useState("");
  const selected = new Set(pending);
  const names = personNames(options, value) || legacySender || "All people";
  const term = search.trim().toLowerCase();
  const visible = options.filter(o => !term || [o.label, o.detail].some(s => s.toLowerCase().includes(term)));
  const unavailable = (pending ?? []).filter(key => !options.some(o => o.value === key));
  function apply(keys: string[]) {
    setPending(undefined);
    if (legacySender || keys.join() !== value.join()) onChange(keys);
  }
  return <>
    <Button className="chat-person-filter" id="chat-person" aria-haspopup="dialog"
      aria-label={`Filter by people, ${names}`} title={names} icon={<TeamOutlined />}
      onClick={() => { setSearch(""); setPending(value); }}>
      {value.length > 1 ? `${value.length} people` : names}
    </Button>
    <Modal title="Filter by people" open={!!pending} width={420}
      onCancel={() => setPending(undefined)} onOk={() => apply(pending ?? [])}
      okText="Apply filter" okButtonProps={{ disabled: !!unavailable.length }}>
      <Input allowClear placeholder="Search names or aliases" value={search}
        onChange={e => setSearch(e.target.value)} />
      <div className="chat-person-summary">
        <span role="status">{selected.size ? `${selected.size} selected` : "All people"}</span>
        <Button size="small" type="link" onClick={() => apply([])}>Show all people</Button>
      </div>
      <div className="chat-person-options">
        {!!unavailable.length && <Button onClick={() => setPending(pending?.filter(k => !unavailable.includes(k)))}>
          Remove unavailable people
        </Button>}
        {!visible.length && <p className="muted">No matching people.</p>}
        {visible.map(o => <Checkbox key={o.value} checked={selected.has(o.value)}
          onChange={e => {
            if (e.target.checked) selected.add(o.value);
            else selected.delete(o.value);
            setPending([...selected]);
          }}>
          <span className="chat-person-choice">
            <span className="chat-sample" data-colour={o.colour} />
            <span>{o.label}<small>{o.detail}</small></span>
          </span>
        </Checkbox>)}
      </div>
    </Modal>
  </>;
}
