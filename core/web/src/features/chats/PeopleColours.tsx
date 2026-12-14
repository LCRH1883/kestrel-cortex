import { LinkSender } from "./LinkSender";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Modal, Select } from "antd";
import { TeamOutlined } from "@ant-design/icons";
import { api } from "@caseorg/api-client/api";
import { usePeople, useSaveSettings, useSetPerson, type ChatRef } from "./api";
import type { ChatDetail } from "./types";
import "./peopleColours.css";

const shades = ["sky", "mint", "peach", "lilac", "rose", "lemon", "aqua", "sand"];
type Person = { id: number; name: string; role: string; colour: string };
type Sender = { key: string; name: string; party?: number | null; detail?: string };
export type Appearance = { colour: string; partyId?: number; person?: string; owner: boolean };
export const senderKey = (name: string, phone: string) => JSON.stringify([name, phone]);

export function usePalette(code: string, senders: Sender[], owner?: string, enabled = true) {
  const client = useQueryClient();
  const path = `proceedings/${code}/chats/colours`;
  const query = useQuery({ queryKey: [path], queryFn: () => api<Person[]>(path), enabled });
  const save = useMutation({
    mutationFn: (body: { party: number; colour: string }) =>
      api<Person[]>(path, { method: "PUT", body: JSON.stringify(body) }),
    onSuccess: data => client.setQueryData([path], data),
  });
  const styles = useMemo(() => {
    const parties = new Map(query.data?.map(p => [p.id, p]));
    const ownParty = senders.find(s => s.key === owner)?.party;
    const used = new Set(senders.map(s => parties.get(s.party ?? -1)?.colour));
    const ownerColour = used.has("sky") ? shades.find(c => !used.has(c)) ?? "sky" : "sky";
    if (owner) used.add(ownerColour);
    const result = new Map<string, Appearance>();
    let index = 0;
    for (const s of senders) {
      const person = parties.get(s.party ?? -1);
      const own = s.key === owner || (!!ownParty && s.party === ownParty);
      const colour = person?.colour ?? (own ? ownerColour : shades.find(c => !used.has(c)) ?? shades[index++ % shades.length]);
      used.add(colour);
      result.set(s.key, { owner: own, partyId: person?.id, person: person?.name, colour });
    }
    return result;
  }, [query.data, senders, owner]);
  return { styles, senders, owner, query, save };
}

export function PeopleColours({ palette, onOwner, onLink, busy, error, ownerHint, readOnly }: {
  palette: ReturnType<typeof usePalette>;
  onOwner?: (key?: string) => void;
  onLink: (key: string, party: number | null) => void;
  busy: boolean;
  error?: Error | null;
  ownerHint?: string;
  readOnly?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { styles, senders, owner, query, save } = palette;
  const options = query.data?.map(p => ({ value: p.id, label: `${p.name} · ${p.role}` }));
  const problem = error ?? query.error ?? save.error;
  const disabled = busy || save.isPending || readOnly;
  return <>
    <Button size="small" aria-label="People &amp; colours" icon={<TeamOutlined />} onClick={() => setOpen(true)}>People &amp; colours</Button>
    <Modal title="People & colours" open={open} onCancel={() => setOpen(false)}
      footer={<Button onClick={() => setOpen(false)}>Done</Button>}>
      <p>Messages from the export owner appear on the right. Other senders appear on the left.</p>
      <label htmlFor="chat-export-owner"><b>Export owner</b></label>
      <select className="chat-owner-select" id="chat-export-owner" value={owner ?? ""}
        disabled={disabled || !onOwner} onChange={e => onOwner?.(e.target.value || undefined)}>
        <option value="">Unknown</option>
        {senders.map(s => <option key={s.key} value={s.key}>{s.name}{s.detail ? ` (${s.detail})` : ""}</option>)}
      </select>
      {ownerHint && <div className="chat-small muted">{ownerHint}</div>}
      <p>Link each sender to a person in this case. Their colour follows them across linked chats. Original messages stay unchanged.</p>
      {problem && <Alert type="error" title={problem.message} />}
      {!senders.length && <p>No senders in this view.</p>}
      {senders.map(s => {
        const style = styles.get(s.key)!;
        return <section className="chat-colour-person" key={s.key}>
          <strong><span className="chat-sample" data-colour={style.colour} /> {s.name} {s.detail}</strong>
          <Select showSearch={{ optionFilterProp: "label" }} allowClear placeholder="Link to case person"
            loading={query.isPending} disabled={disabled} aria-label={`Case person for ${s.name}`}
            value={style.person ? s.party : undefined} options={options}
            onChange={id => onLink(s.key, id ?? null)} />
          {style.person && s.party && <div className="chat-swatches" role="group" aria-label={`Colour for ${style.person}`}>
            {shades.map(colour => <button type="button" key={colour} data-colour={colour}
              disabled={disabled} aria-pressed={style.colour === colour} title={colour} aria-label={colour}
              onClick={() => save.mutate({ party: s.party!, colour })}>{style.colour === colour && "✓"}</button>)}
          </div>}
        </section>;
      })}
    </Modal>
  </>;
}

export function useFiledColours(chat: ChatRef, detail?: ChatDetail) {
  const [target, setTarget] = useState<string>();
  const people = usePeople(chat);
  const link = useSetPerson(chat);
  const settings = useSaveSettings(chat);
  const senders = useMemo(() => (people.data?.people ?? []).filter(p => p.in_reading).map(p => ({
    key: senderKey(p.name, p.phone), name: p.name, detail: p.phone || p.handle, party: p.resolved_party, raw: p,
  })), [people.data]);
  const self = detail?.participants.find(p => p.is_self);
  const owner = self ? senderKey(self.name, self.phone) : undefined;
  const palette = usePalette(chat.code, senders, owner, !!chat.label);
  const fixed = detail?.platform === "sms" || (detail?.platform === "teams" && !!self);
  const selected = senders.find(s => s.key === target)?.raw;
  return { styles: palette.styles, openLink: setTarget, control: <>
    {selected && target && <LinkSender palette={palette} senderKey={target} count={selected.message_count}
      onClose={() => setTarget(undefined)} onSave={(party, new_person) => link.mutateAsync({
        name: selected.name, phone: selected.phone, display_name: selected.display_name, note: selected.note,
        party, new_person,
      })} />}
    <PeopleColours palette={palette}
    busy={link.isPending || settings.isPending || !!detail?.pending} readOnly={!detail?.parse?.current}
    error={people.error ?? link.error ?? settings.error}
    ownerHint={fixed ? "Direction comes from the export." : "Changing the owner queues a new reading of this chat."}
    onOwner={fixed ? undefined : key => settings.mutate({ self_name: senders.find(s => s.key === key)?.name ?? "" })}
    onLink={(key, party) => {
      const p = senders.find(s => s.key === key)!.raw;
      link.mutate({ name: p.name, phone: p.phone, display_name: p.display_name, note: p.note, party });
    }} /></> };
}
