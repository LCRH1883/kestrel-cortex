import { CheckOutlined, CloseOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Modal, Select, Spin } from "antd";
import { useState } from "react";
import { useApplyMatch, useLocalMatches, usePeople, type ChatRef } from "../api";
import { plural } from "../format";
import type { SenderMatch } from "../types";
import { AskPanel, RunHead, SentDetails, useAssistFlow } from "./AssistParts";
import "./profiles.css";

const BASIS = {
  phone: "Same phone number",
  account: "Same account",
  name: "Same name only (a suggestion)",
  ai: "AI suggestion",
} as const;

type Parties = { id: number; name: string; role: string }[];

/**
 * Senders of this chat who are also in other chats of the case. Matches from the same number or account need no
 * AI; the same name alone, and anything an AI finds, is only a suggestion with its reasons. Accepting gives both
 * senders the same name (or party) in their own chats; nothing else changes.
 */
export function MatchesModal({ chat, onClose }: { chat: ChatRef; onClose: () => void }) {
  const local = useLocalMatches(chat);
  const parties = usePeople(chat).data?.parties ?? [];
  const flow = useAssistFlow(chat, "participant_match");
  const r = flow.run;
  const aiMatches = (r?.status === "done" && (r.proposal as { matches?: SenderMatch[] } | null)?.matches) || [];

  return (
    <Modal
      open
      title="The same person in other chats"
      width={900}
      onCancel={onClose}
      destroyOnHidden
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="chat-assist">
        <section aria-label="Found from numbers, accounts and names">
          <h3 className="chat-prof-h">Found by the app</h3>
          {local.isPending && <Spin />}
          {local.isError && <Alert type="error" showIcon title={local.error.message} />}
          {local.data && local.data.matches.length === 0 && (
            <p className="muted">
              No sender here has the same number, account or name as one in the other{" "}
              {plural(local.data.chats, "chat")} of this case.
            </p>
          )}
          <MatchList chat={chat} matches={local.data?.matches ?? []} parties={parties} />
        </section>

        <section aria-label="Suggested by AI">
          <h3 className="chat-prof-h">Suggested by AI</h3>
          {!flow.runId && (
            <AskPanel
              flow={flow}
              label="Ask AI for more"
              sends={
                <>
                  The AI looks for nicknames, numbers written differently and names in another script. <b>What is
                  sent:</b> the list of senders of this chat and of the other chats (names, numbers, accounts, message
                  counts), no messages. Chats that may not go to this AI are left out.
                </>
              }
            />
          )}
          {flow.runId && !r && <Spin />}
          {r && (
            <>
              <RunHead chat={chat} run={r} working={flow.working} onAgain={flow.reset} />
              {!!r.checks.skipped_chats && (
                <p className="muted chat-small">{plural(r.checks.skipped_chats, "chat")} left out by the sharing check.</p>
              )}
              <MatchList chat={chat} matches={aiMatches} parties={parties} runId={r.run_id} />
              <SentDetails run={r} what="sender lists" />
            </>
          )}
        </section>
      </div>
    </Modal>
  );
}

function MatchList({ chat, matches, parties, runId }: { chat: ChatRef; matches: SenderMatch[]; parties: Parties; runId?: string }) {
  if (!matches.length) return null;
  return (
    <ul className="chat-match-list" aria-label="Matches">
      {matches.map((m) => (
        <MatchRow
          key={`${m.this.name}|${m.this.phone}|${m.other.label}|${m.other.name}|${m.other.phone}`}
          chat={chat}
          m={m}
          parties={parties}
          runId={runId}
        />
      ))}
    </ul>
  );
}

function who(s: SenderMatch["this"]) {
  return [s.name, s.phone, s.handle].filter(Boolean).join(" · ");
}

function MatchRow({ chat, m, parties, runId }: { chat: ChatRef; m: SenderMatch; parties: Parties; runId?: string }) {
  const apply = useApplyMatch(chat);
  const [name, setName] = useState(m.this.name.length >= m.other.name.length ? m.this.name : m.other.name);
  const [party, setParty] = useState<number | null>(null);
  const [done, setDone] = useState<"" | "accepted" | "declined">("");
  const send = (accept: boolean) =>
    apply.mutate(
      {
        this: { name: m.this.name, phone: m.this.phone },
        other_label: m.other.label,
        other: { name: m.other.name, phone: m.other.phone },
        display_name: name.trim(),
        party,
        run_id: runId,
        accept,
      },
      { onSuccess: () => setDone(accept ? "accepted" : "declined") },
    );
  return (
    <li className="chat-match">
      <div className="chat-match-who">
        <span>
          <b>{who(m.this)}</b> <span className="muted">here</span>
        </span>
        <span aria-hidden>↔</span>
        <span>
          <b>{who(m.other)}</b> <span className="muted">in {m.other.label} {m.other.title}</span>
        </span>
      </div>
      <p className="chat-small">
        <span className={`dot ${m.certain ? "m-ok" : "m-warn"}`} aria-hidden /> {BASIS[m.basis]}
        {m.reasons.length > 0 && m.basis === "ai" && <>: {m.reasons.join(" ")}</>}
      </p>
      {done ? (
        <p className="chat-small">
          {done === "accepted" ? `Done: both are shown as “${name.trim() || parties.find((p) => p.id === party)?.name}”.` : "Turned down."}
        </p>
      ) : (
        <div className="chat-match-act">
          <Input aria-label="Name to show for both" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
          {parties.length > 0 && (
            <Select
              aria-label="Party of the case (optional)"
              allowClear
              placeholder="Party (optional)"
              value={party ?? undefined}
              onChange={(v) => setParty(v ?? null)}
              options={parties.map((p) => ({ value: p.id, label: `${p.name} (${p.role})` }))}
            />
          )}
          <Button type="primary" size="small" icon={<CheckOutlined />} loading={apply.isPending} onClick={() => send(true)}>
            Same person
          </Button>
          {runId && (
            <Button size="small" icon={<CloseOutlined />} disabled={apply.isPending} onClick={() => send(false)}>
              Not the same
            </Button>
          )}
        </div>
      )}
      {apply.isError && <Alert type="error" showIcon title={apply.error.message} />}
    </li>
  );
}
