import { Alert, App as AntApp, Button, Select, Spin } from "antd";
import { useEffect, useId, useState } from "react";
import { useChatSources } from "../api";
import { plural } from "../format";
import { AskPanel, RunHead, SentDetails, useAssistFlow } from "../profiles/AssistParts";
import type { MentionGroup, MentionList, NameProposal } from "./mentionsApi";
import { useRefreshMentions, useResolveName } from "./mentionsApi";

/**
 * Ask an AI for people named in one chat who aren't recorded yet. Each question sends the next batch of that chat's
 * messages; what passes the checks joins the list below as new names.
 */
export function AskForNames({ code }: { code: string }) {
  const fid = useId();
  const chats = (useChatSources(code).data?.sources ?? []).filter((s) => s.status === "ready" || s.status === "needs_review");
  const [label, setLabel] = useState<string>();
  const chosen = label ?? chats[0]?.label;
  return (
    <section className="chat-mentions-ai" aria-label="Names not recorded yet">
      <h3 className="chat-prof-h">Names not recorded yet</h3>
      {chats.length === 0 ? (
        <p className="muted">No chat of this case has been read yet.</p>
      ) : (
        <>
          <div className="chat-mentions-bar">
            <label htmlFor={`${fid}-chat`}>Chat to read</label>
            <Select
              id={`${fid}-chat`}
              value={chosen}
              onChange={setLabel}
              style={{ minWidth: 280 }}
              options={chats.map((s) => ({ value: s.label, label: `${s.label} · ${s.title || s.platform_label}` }))}
            />
          </div>
          {chosen && <AskOneChat key={chosen} code={code} label={chosen} />}
        </>
      )}
    </section>
  );
}

function AskOneChat({ code, label }: { code: string; label: string }) {
  const flow = useAssistFlow({ code, label }, "name_proposals");
  const refresh = useRefreshMentions(code);
  const r = flow.run;
  const p = r?.proposal as NameProposal | null | undefined;
  const finished = r?.status === "done";
  useEffect(() => {
    if (finished) refresh();
  }, [finished, r?.run_id]); // eslint-disable-line react-hooks/exhaustive-deps
  const more = !!p && p.to_seq < p.last_message;
  return (
    <>
      {!flow.runId && (
        <AskPanel
          flow={flow}
          label="Ask AI for names"
          sends={
            <>
              The AI reads the next messages of this chat and lists the people named in them.{" "}
              <b>What is sent:</b> those messages as written, with senders' names, up to about 20,000 characters. The
              names of the case's people are not sent. Local AI is the safer choice.
            </>
          }
        />
      )}
      {flow.runId && !r && <Spin />}
      {r && (
        <div className="chat-assist">
          <RunHead chat={{ code, label }} run={r} working={flow.working} onAgain={flow.reset} readyText="answered: the names are in the list below" />
          {p && (
            <p className="chat-small" role="status">
              Messages {p.from_seq}–{p.to_seq} of {p.last_message} read. {plural(p.added, "new name")} added to the
              list below
              {p.already_recorded > 0 && `; ${p.already_recorded} already recorded for people of the case`}
              {p.already_rejected > 0 && `; ${p.already_rejected} rejected before`}.
            </p>
          )}
          {finished && <SentDetails run={r} what="messages as written" />}
          {finished && more && (
            <div>
              <Button
                loading={flow.start.isPending}
                onClick={() => {
                  flow.reset();
                  flow.ask();
                }}
              >
                Ask about the next messages
              </Button>
            </div>
          )}
          {finished && p && !more && <p className="muted chat-small">Every message of this chat has been read for names.</p>}
          {flow.start.isError && <Alert type="error" showIcon title={flow.start.error.message} />}
        </div>
      )}
    </>
  );
}

/** The header of a new name: create a person, add it as someone's alias, or reject it, everywhere it was found. */
export function NewNameActions({ code, group, list }: { code: string; group: MentionGroup; list: MentionList }) {
  const fid = useId();
  const resolve = useResolveName(code);
  const { message } = AntApp.useApp();
  const [party, setParty] = useState<number>();
  const waiting = group.counts.candidate > 0;
  if (!waiting) return null;
  const go = (action: "person" | "alias" | "reject") =>
    resolve.mutate(
      { term: group.term, action, party: action === "alias" ? party : undefined },
      { onSuccess: (out) => message.success(out.recorded ? `Recorded: ${out.recorded}` : `“${group.name}” rejected`) },
    );
  return (
    <div className="chat-mentions-new">
      {group.note && <p className="muted chat-small">AI note: {group.note}</p>}
      <div className="chat-mentions-bar">
        {list.can_add_person && (
          <Button size="small" loading={resolve.isPending} onClick={() => go("person")}>
            Add “{group.name}” as a person of the case
          </Button>
        )}
        <label htmlFor={`${fid}-alias`} className="chat-small">
          or an alias of
        </label>
        <Select
          id={`${fid}-alias`}
          size="small"
          placeholder="Choose a person"
          value={party}
          onChange={setParty}
          style={{ minWidth: 200 }}
          options={list.parties.map((x) => ({ value: x.id, label: `${x.name} (${x.role})` }))}
        />
        <Button size="small" disabled={party == null} loading={resolve.isPending} onClick={() => go("alias")}>
          Add as alias
        </Button>
        <Button size="small" loading={resolve.isPending} onClick={() => go("reject")}>
          Not a person to record
        </Button>
      </div>
      {resolve.isError && <Alert type="error" showIcon title={resolve.error.message} />}
    </div>
  );
}
