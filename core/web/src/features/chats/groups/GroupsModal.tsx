import { CheckOutlined, CloseOutlined, DeleteOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, Modal, Spin } from "antd";
import { useId, useState } from "react";
import { useChatGroups, useRemoveGroup, useSaveGroup } from "../api";
import { localMinute, coverage, plural } from "../format";
import type { ChatGroup, GroupCandidate, GroupChat, GroupPair } from "../types";
import { AskPanel, RunHead, SentDetails, useAssistFlow } from "../profiles/AssistParts";
import "../profiles/profiles.css";
import "./groups.css";

const BASIS = {
  identical: "Identical copies of one chat file",
  teams_parts: "Parts of one Teams chat",
  overlap: "Overlapping exports of one chat",
  mixed: "Copies and parts of one chat",
  ai: "AI suggestion, not confirmed by the files",
} as const;

/**
 * Which chats of the case are one conversation: parts of a split Teams chat, a zip and its unzipped copy, the same
 * chat exported again. The app finds them from the files themselves (hashes, Teams message ids, shared messages);
 * an AI can suggest more from the chat list alone. Saving only names a group over the chats: nothing is merged.
 * ``anchor`` is the chat an AI question is logged under (any chat of the case that has been read).
 */
export function GroupsModal({ code, anchor, onClose }: { code: string; anchor?: string; onClose: () => void }) {
  const all = useChatGroups(code, true);
  const d = all.data;
  return (
    <Modal
      open
      title="Copies and parts of the same chat"
      width={900}
      onCancel={onClose}
      destroyOnHidden
      footer={<Button onClick={onClose}>Close</Button>}
    >
      <div className="chat-assist">
        <p className="muted">
          Saving a group only puts a name over its chats in the list. No chat is merged, changed or removed, and you can
          take the group away again.
        </p>
        {all.isPending && <Spin />}
        {all.isError && <Alert type="error" showIcon title={all.error.message} />}
        {d && (
          <>
            <section aria-label="Found by the app">
              <h3 className="chat-prof-h">Found by the app</h3>
              {(d.candidates ?? []).length === 0 && (
                <p className="muted">
                  No {d.groups.length > 0 ? "further " : ""}chats among the {plural(d.chats, "chat")} of this case share
                  a file, Teams messages or enough of the same messages.
                </p>
              )}
              <CandidateList code={code} found={d.candidates ?? []} origin="local" />
            </section>
            {anchor && <AiSection code={code} anchor={anchor} saved={d.groups} />}
            <SavedList code={code} title="Saved groups" groups={d.groups} none="No groups saved yet." />
            {d.separate.length > 0 && <SavedList code={code} title="Marked as not the same" groups={d.separate} />}
          </>
        )}
      </div>
    </Modal>
  );
}

function AiSection({ code, anchor, saved }: { code: string; anchor: string; saved: ChatGroup[] }) {
  const flow = useAssistFlow({ code, label: anchor }, "import_grouping");
  const r = flow.run;
  const proposal = r?.status === "done" ? (r.proposal as { groups?: GroupCandidate[]; known?: number } | null) : null;
  const inSaved = (c: GroupCandidate) =>
    saved.some((g) => c.chats.every((x) => g.chats.some((y) => y.label === x.label)));
  return (
    <section aria-label="Suggested by AI">
      <h3 className="chat-prof-h">Suggested by AI</h3>
      {!flow.runId && (
        <AskPanel
          flow={flow}
          label="Ask AI for more"
          sends={
            <>
              The AI looks for chats the files alone do not tie together: parts that do not overlap, or the same chat
              under another name. <b>What is sent:</b> one line per chat (label, app, title, names of the people in it,
              first and last time, number of messages, file name). No messages. Chats that may not go to this AI are
              left out.
            </>
          }
        />
      )}
      {flow.runId && !r && <Spin />}
      {r && (
        <>
          <RunHead chat={{ code, label: anchor }} run={r} working={flow.working} onAgain={flow.reset} />
          {!!r.checks.skipped_chats && (
            <p className="muted chat-small">{plural(r.checks.skipped_chats, "chat")} left out by the sharing check.</p>
          )}
          {!!proposal?.known && (
            <p className="muted chat-small">
              {plural(proposal.known, "suggestion")} left out: the app had already found{" "}
              {proposal.known === 1 ? "it" : "them"} from the files.
            </p>
          )}
          <CandidateList
            code={code}
            found={(proposal?.groups ?? []).filter((c) => !inSaved(c))}
            origin="ai"
            runId={r.run_id}
          />
          <SentDetails run={r} what="the chat list, no messages" />
          {r.status === "done" && r.outcome === "pending" && (
            <Button size="small" onClick={flow.reset}>
              Ask again
            </Button>
          )}
        </>
      )}
    </section>
  );
}

function CandidateList({
  code,
  found,
  origin,
  runId,
}: {
  code: string;
  found: GroupCandidate[];
  origin: "local" | "ai";
  runId?: string;
}) {
  if (!found.length) return null;
  return (
    <ul className="chat-match-list" aria-label="Chats that may be one conversation">
      {found.map((c) => (
        <CandidateRow key={c.key} code={code} c={c} origin={origin} runId={runId} />
      ))}
    </ul>
  );
}

function ChatLines({ chats }: { chats: GroupChat[] }) {
  return (
    <ul className="chat-group-chats" aria-label="Chats">
      {chats.map((x) => (
        <li key={x.label}>
          <span className="id">{x.label}</span>
          <b>{x.title || x.file}</b>
          <span className="muted chat-small">
            {x.platform_label} · {plural(x.message_count, "message")} · {coverage(x.first, x.last)} · file {x.file}
          </span>
        </li>
      ))}
    </ul>
  );
}

const minute = (local: string) => localMinute(local) ?? local;

/** In plain words, what the files say two chats have in common. */
function pairFact(p: GroupPair): { sure: boolean; text: string } {
  const both = `${p.a} and ${p.b}`;
  if (p.identical) return { sure: true, text: `${both} are the same chat file (identical sha256).` };
  const span = p.first ? `, from ${minute(p.first)} to ${minute(p.last)}` : "";
  if (p.shared_ids > 0) {
    const thread = p.thread_id ? " They are also one conversation in the Purview report." : "";
    return {
      sure: true,
      text: `${both} hold ${plural(p.shared_ids, "Teams message")} with the same message id${span}.${thread}`,
    };
  }
  if (p.thread_id)
    return { sure: true, text: `${both} are one conversation in the Purview report (ThreadId ${p.thread_id}).` };
  const shared = `${both} have ${plural(p.shared_text, "message")} in common (same minute, sender and text) of ${p.of.toLocaleString()} in the smaller chat${span}`;
  return p.basis === "overlap"
    ? { sure: true, text: `${shared}.` }
    : { sure: false, text: `${shared}: too few to tell.` };
}

function CandidateRow({
  code,
  c,
  origin,
  runId,
}: {
  code: string;
  c: GroupCandidate;
  origin: "local" | "ai";
  runId?: string;
}) {
  const save = useSaveGroup(code);
  const fid = useId();
  const [name, setName] = useState(c.extends?.label || c.suggested_label);
  const [done, setDone] = useState<"" | "saved" | "apart">("");
  const send = (same: boolean) =>
    save.mutate(
      { labels: c.chats.map((x) => x.label), label: same ? name.trim() : "", same, origin, run_id: runId },
      { onSuccess: () => setDone(same ? "saved" : "apart") },
    );
  return (
    <li className="chat-match">
      <p>
        <b>{BASIS[c.basis]}</b> <span className="muted">· {plural(c.chats.length, "chat")}</span>
      </p>
      <ChatLines chats={c.chats} />
      <ul className="chat-group-facts" aria-label="Why">
        {(c.reasons ?? []).map((reason, i) => (
          <li key={`r${i}`}>
            <span className="dot m-warn" aria-hidden />
            <span>AI: {reason}</span>
          </li>
        ))}
        {c.pairs.map((p) => {
          const fact = pairFact(p);
          return (
            <li key={`${p.a}|${p.b}`}>
              <span className={`dot ${fact.sure ? "m-ok" : "m-warn"}`} aria-hidden />
              <span>
                {origin === "ai" ? "Checked in the files: " : ""}
                {fact.text}
              </span>
            </li>
          );
        })}
        {origin === "ai" && c.pairs.length === 0 && (
          <li>
            <span className="dot m-warn" aria-hidden />
            <span>
              Checked in the files: these chats share no file, Teams message or message text. Parts that do not overlap
              look like this too, so open them and compare before you save.
            </span>
          </li>
        )}
        {c.extends && (
          <li>
            <span className="dot m-ok" aria-hidden />
            <span>Some of these are already in your group “{c.extends.label}”. Saving puts them all in one group.</span>
          </li>
        )}
      </ul>
      {done ? (
        <p className="chat-small">
          {done === "saved"
            ? `Saved as “${name.trim()}”.`
            : "Marked as not the same. They will not be offered together again."}
        </p>
      ) : (
        <div className="chat-group-act">
          <label htmlFor={`${fid}-name`}>Name of the conversation</label>
          <Input id={`${fid}-name`} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
          <Button
            type="primary"
            size="small"
            icon={<CheckOutlined />}
            loading={save.isPending}
            disabled={!name.trim()}
            onClick={() => send(true)}
          >
            Save group
          </Button>
          <Button size="small" icon={<CloseOutlined />} disabled={save.isPending} onClick={() => send(false)}>
            Not the same
          </Button>
        </div>
      )}
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}
    </li>
  );
}

function SavedList({ code, title, groups, none }: { code: string; title: string; groups: ChatGroup[]; none?: string }) {
  const remove = useRemoveGroup(code);
  return (
    <section aria-label={title}>
      <h3 className="chat-prof-h">{title}</h3>
      {groups.length === 0 && none && <p className="muted">{none}</p>}
      {groups.length > 0 && (
        <ul className="chat-match-list">
          {groups.map((g) => (
            <li className="chat-match" key={g.id}>
              <div className="chat-group-saved">
                <span>
                  <b>{g.same ? g.label : "Not the same conversation"}</b>{" "}
                  <span className="muted">
                    · {plural(g.chats.length, "chat")}
                    {g.origin === "ai" ? " · suggested by AI, saved by you" : ""}
                  </span>
                </span>
                <Button
                  size="small"
                  icon={<DeleteOutlined />}
                  loading={remove.isPending && remove.variables === g.id}
                  onClick={() => remove.mutate(g.id)}
                  aria-label={
                    g.same
                      ? `Remove the group ${g.label}`
                      : `Forget that ${g.chats.map((x) => x.label).join(" and ")} are not the same`
                  }
                >
                  {g.same ? "Remove group" : "Forget this"}
                </Button>
              </div>
              <ChatLines chats={g.chats} />
              {g.note && <p className="chat-small">{g.note}</p>}
            </li>
          ))}
        </ul>
      )}
      {remove.isError && <Alert type="error" showIcon title={remove.error.message} />}
    </section>
  );
}
