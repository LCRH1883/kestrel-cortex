import { Alert, Button, Modal, Segmented, Select, Spin } from "antd";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { plural } from "../format";
import {
  useDecideMentions,
  useMentions,
  useScanMentions,
  type Mention,
  type MentionGroup,
  type MentionList,
  type MentionStatus,
} from "./mentionsApi";
import { AskForNames, NewNameActions } from "./NewNames";
import "./mentions.css";

const SHOWN: { value: MentionStatus | ""; label: string }[] = [
  { value: "candidate", label: "To review" },
  { value: "confirmed", label: "Confirmed" },
  { value: "rejected", label: "Not them" },
  { value: "", label: "All" },
];

/**
 * Names of the case's people found in the text of its chats (local, no AI). The app looks only for the names and
 * aliases recorded for the parties of the case; each hit waits for you to say whether it is that person.
 */
export function MentionsModal({ code, onClose }: { code: string; onClose: () => void }) {
  const [status, setStatus] = useState<MentionStatus | "">("candidate");
  const list = useMentions(code, status);
  const scan = useScanMentions(code);
  const d = list.data;
  return (
    <Modal
      open
      title="People named in messages"
      width={920}
      onCancel={onClose}
      destroyOnHidden
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="chat-mentions">
        <p className="muted">
          The app looks in every chat of this case for the names, short names and aliases recorded for its parties.
          A first name or another spelling is found only once you add it as an alias. An AI can also read a chat for
          names nobody has recorded yet. Nothing counts until you confirm it.
        </p>
        <div className="chat-mentions-bar">
          <Button type="primary" loading={scan.isPending} onClick={() => scan.mutate()}>
            Look for names
          </Button>
          {scan.data && (
            <span role="status">
              {plural(scan.data.new, "new name")} found in {plural(scan.data.chats, "chat")} (
              {plural(scan.data.names, "recorded name")} looked for).
            </span>
          )}
          <Segmented<MentionStatus | "">
            aria-label="Show"
            options={SHOWN}
            value={status}
            onChange={setStatus}
          />
        </div>
        {scan.isError && <Alert type="error" showIcon title={scan.error.message} />}
        {list.isPending && <Spin />}
        {list.isError && <Alert type="error" showIcon title={list.error.message} />}
        {d && d.groups.length === 0 && (
          <p className="muted">No names found yet. Choose “Look for names” after adding people and their aliases.</p>
        )}
        <AskForNames code={code} />
        {d?.groups.map((g) => (
          <PersonGroup key={g.key} code={code} group={g} list={d} />
        ))}
      </div>
    </Modal>
  );
}

function counts(g: MentionGroup) {
  return `${g.counts.candidate} to review · ${g.counts.confirmed} confirmed · ${g.counts.rejected} not them`;
}

function PersonGroup({ code, group, list }: { code: string; group: MentionGroup; list: MentionList }) {
  const decide = useDecideMentions(code);
  const [chosen, setChosen] = useState<number>();
  const open = group.mentions.filter((m) => m.status === "candidate");
  const isNew = group.kind === "new";
  const who = group.party?.name ?? (isNew ? `New name: ${group.name}` : "Fits more than one person");
  const choices = list.parties.filter((p) => !group.party && group.mentions.some((m) => m.possible.includes(p.id)));
  const party = group.party?.id ?? chosen;
  return (
    <section className="chat-mentions-person" aria-label={who}>
      <header>
        <h3 className="chat-prof-h">{who}</h3>
        <span className="muted">{counts(group)}</span>
        {group.kind === "several" && open.length > 0 && (
          <Select
            size="small"
            aria-label="Who these names are"
            placeholder="Who is it?"
            value={chosen}
            onChange={setChosen}
            options={choices.map((p) => ({ value: p.id, label: `${p.name} (${p.role})` }))}
            style={{ minWidth: 200 }}
          />
        )}
        {!isNew && open.length > 1 && (
          <>
            <Button
              size="small"
              disabled={party == null}
              loading={decide.isPending}
              onClick={() => decide.mutate({ ids: open.map((m) => m.id), status: "confirmed", party })}
            >
              Confirm all {open.length} shown
            </Button>
            <Button
              size="small"
              loading={decide.isPending}
              onClick={() => decide.mutate({ ids: open.map((m) => m.id), status: "rejected" })}
            >
              None of these are them
            </Button>
          </>
        )}
      </header>
      {isNew && <NewNameActions code={code} group={group} list={list} />}
      {decide.isError && <Alert type="error" showIcon title={decide.error.message} />}
      {group.mentions.length === 0 && <p className="muted">None shown with this filter.</p>}
      <ul className="chat-mentions-rows">
        {group.mentions.map((m) => (
          <MentionRow
            key={m.id}
            code={code}
            m={m}
            busy={decide.isPending}
            canConfirm={!isNew && party != null}
            onDecide={(s) => decide.mutate({ ids: [m.id], status: s, party: s === "confirmed" ? party : undefined })}
          />
        ))}
      </ul>
    </section>
  );
}

function MentionRow(props: {
  code: string;
  m: Mention;
  busy: boolean;
  canConfirm: boolean;
  onDecide: (s: MentionStatus) => void;
}) {
  const { code, m, busy, canConfirm, onDecide } = props;
  const where = `${m.label} · message ${m.seq}`;
  return (
    <li>
      <div className="chat-mentions-where">
        {m.current ? (
          <RefLink to={chatUrl(code, m.label, { v: m.version, gen: m.generation ?? undefined, msg: m.seq })}>{where}</RefLink>
        ) : (
          <span>{where} (not in the current reading)</span>
        )}
        {m.sent_local && <span className="muted">{m.sent_local.replace("T", " ")}</span>}
        {m.sender && <span className="muted">from {m.sender}</span>}
      </div>
      <p className="chat-mentions-text">
        {m.text ? (
          <>
            {m.text.before}
            <mark>{m.text.name}</mark>
            {m.text.after}
          </>
        ) : (
          <span className="muted">“{m.raw_name}”, message text not shown</span>
        )}
      </p>
      <div className="chat-mentions-act">
        <span className={`chat-mentions-state is-${m.status}`}>{m.status_label}</span>
        {m.status !== "confirmed" && canConfirm && (
          <Button size="small" type="link" disabled={!canConfirm || busy} onClick={() => onDecide("confirmed")}>
            This is them
          </Button>
        )}
        {m.status !== "rejected" && (
          <Button size="small" type="link" disabled={busy} onClick={() => onDecide("rejected")}>
            Not them
          </Button>
        )}
        {m.status !== "candidate" && (
          <Button size="small" type="link" disabled={busy} onClick={() => onDecide("candidate")}>
            Review again
          </Button>
        )}
      </div>
    </li>
  );
}
