import { TeamOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Select, Spin } from "antd";
import { useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useIdentify, usePeople, useSetPerson, type ChatRef } from "../api";
import { plural } from "../format";
import type { ChatPerson } from "../types";
import { MatchesModal } from "./MatchesModal";

/**
 * Settings tab: the name to show for each sender, or the party of the case they are. The export's own
 * name is always kept; these are your names on top, saved at once, with no re-read. Give two senders the
 * same name (or party) and they read as one person.
 */
export function PeopleSection({ chat, readOnly }: { chat: ChatRef; readOnly?: boolean }) {
  const people = usePeople(chat);
  const setPerson = useSetPerson(chat);
  const rows = people.data?.people ?? [];
  const parties = people.data?.parties ?? [];
  const [matching, setMatching] = useState(false);
  return (
    <PanelSection title="Names" count={rows.length}>
      {people.isPending && <Spin size="small" className="chat-side-pad" />}
      {people.isError && <Alert type="error" showIcon title={people.error.message} />}
      {rows.length > 0 && (
        <p className="muted chat-small chat-prof-pad">
          How each sender is shown. The name as written in the export is kept; changing these needs no re-read.
        </p>
      )}
      <ul className="chat-names" aria-label="Sender names">
        {rows.map((p) => (
          <PersonRow
            key={`${p.name}|${p.phone}`}
            chat={chat}
            person={p}
            parties={parties}
            readOnly={readOnly}
            saving={setPerson.isPending && setPerson.variables?.name === p.name}
            onSave={(change) =>
              setPerson.mutate({
                name: p.name,
                phone: p.phone,
                display_name: p.display_name,
                party: p.party?.id ?? null,
                note: p.note,
                ...change,
              })
            }
          />
        ))}
      </ul>
      {setPerson.isError && <Alert type="error" showIcon title={setPerson.error.message} />}
      {!readOnly && rows.length > 0 && (
        <Button size="small" className="chat-prof-pad" icon={<TeamOutlined />} onClick={() => setMatching(true)}>
          Same person in other chats…
        </Button>
      )}
      {matching && <MatchesModal chat={chat} onClose={() => setMatching(false)} />}
    </PanelSection>
  );
}

function PersonRow({
  chat,
  person: p,
  parties,
  readOnly,
  saving,
  onSave,
}: {
  chat: ChatRef;
  person: ChatPerson;
  parties: { id: number; name: string; role: string }[];
  readOnly?: boolean;
  saving: boolean;
  onSave: (change: { display_name?: string; party?: number | null }) => void;
}) {
  const [name, setName] = useState(p.display_name);
  const who = p.name + (p.phone ? ` (${p.phone})` : "");
  return (
    <li className="chat-name">
      <div className="chat-name-head">
        <b>{who}</b>
        <span className="muted chat-small">
          {p.in_reading ? plural(p.message_count, "message") : "not in the current reading"}
          {p.is_self && " · owner"}
        </span>
      </div>
      {p.handle && <div className="muted chat-small chat-hash">Account: {p.handle}</div>}
      {p.inherited && (
        <div className="muted chat-small">
          Shown as “{p.shown}”, the name this account was given under another name or in another chat. Type a name
          here to use a different one in this chat.
        </div>
      )}
      <Input
        size="small"
        aria-label={`Name to show for ${who}`}
        placeholder={p.party?.name ?? (p.inherited || p.link ? p.shown : p.name)}
        value={name}
        disabled={readOnly}
        maxLength={200}
        onChange={(e) => setName(e.target.value)}
        onBlur={() => name.trim() !== p.display_name && onSave({ display_name: name.trim() })}
        onPressEnter={(e) => (e.target as HTMLInputElement).blur()}
        suffix={saving ? <Spin size="small" /> : undefined}
      />
      <Recognised chat={chat} person={p} parties={parties} who={who} readOnly={readOnly} />
      <Select
        size="small"
        aria-label={`Party of the case that ${who} is`}
        allowClear
        disabled={readOnly}
        placeholder={parties.length ? "Party of the case (optional)" : "No parties in this case yet"}
        value={p.party?.id}
        options={parties.map((x) => ({
          value: x.id,
          label: `${x.name} · ${x.role}`,
        }))}
        onChange={(party) => onSave({ party: party ?? null })}
      />
    </li>
  );
}

/**
 * Whether this sender is recognised as a person of the case: by a verified number or account (shown), or only
 * suggested (a name, an unverified number). "This is them" adds the sender's number, account and name to that
 * person, so they are recognised in every chat.
 */
function Recognised({
  chat,
  person: p,
  parties,
  who,
  readOnly,
}: {
  chat: ChatRef;
  person: ChatPerson;
  parties: { id: number; name: string; role: string }[];
  who: string;
  readOnly?: boolean;
}) {
  const identify = useIdentify(chat);
  const [choosing, setChoosing] = useState(false);
  const confirm = (party: number) =>
    identify.mutate({ name: p.name, phone: p.phone, party }, { onSuccess: () => setChoosing(false) });
  return (
    <div className="chat-small chat-recognised">
      {p.link && (
        <div>
          <span className="dot m-ok" aria-hidden /> {p.display_name ? "Also" : "Shown as"} <b>{p.link.party.name}</b>:{" "}
          {p.link.label} ({p.link.identifier})
        </div>
      )}
      {p.suggested.map((h) => (
        <div key={h.party.id}>
          <span className="dot m-warn" aria-hidden /> Maybe <b>{h.party.name}</b>: {h.label}
          {h.by !== "name" && !h.verified && " (not verified)"}{" "}
          {!readOnly && (
            <Button size="small" type="link" loading={identify.isPending} onClick={() => confirm(h.party.id)}>
              This is them
            </Button>
          )}
        </div>
      ))}
      {!readOnly && !p.link && !p.party && parties.length > 0 && p.in_reading && (p.phone || p.handle || !p.is_self) &&
        (choosing ? (
          <Select
            size="small"
            autoFocus
            defaultOpen
            aria-label={`Person of the case that ${who} is, recognised in every chat`}
            placeholder="Whose number or account is this?"
            options={parties.map((x) => ({ value: x.id, label: `${x.name} · ${x.role}` }))}
            onChange={(party: number) => confirm(party)}
            onBlur={() => setChoosing(false)}
          />
        ) : (
          <Button size="small" type="link" className="chat-link-btn" onClick={() => setChoosing(true)}>
            Recognise as a person of the case…
          </Button>
        ))}
      {identify.isError && <Alert type="error" showIcon title={identify.error.message} />}
    </div>
  );
}
