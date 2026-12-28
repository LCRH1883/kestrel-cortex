import { CheckOutlined, CloseOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Modal, Space, Spin } from "antd";
import { useDecideAssist, type ChatRef } from "../api";
import { plural } from "../format";
import type { Activity, AssistRun, TimezoneProposal } from "../types";
import { AskPanel, RunHead, SentDetails, useAssistFlow } from "./AssistParts";
import "./profiles.css";

const hh = (h: number) => `${String(((h % 24) + 24) % 24).padStart(2, "0")}:00`;

/**
 * Which timezone the exporting phone was probably set to (plan §5.6). The answer is never applied by itself:
 * "Use this timezone" only fills the setting, which you then save (a re-read).
 */
export function TimezoneHintModal({
  chat,
  current,
  onClose,
  onUse,
}: {
  chat: ChatRef;
  current: string;
  onClose: () => void;
  onUse: (zone: string) => void;
}) {
  const flow = useAssistFlow(chat, "timezone_hint");
  const decide = useDecideAssist(chat, flow.runId);
  const r = flow.run;
  const proposal = r?.proposal as TimezoneProposal | null | undefined;

  return (
    <Modal
      open
      title="Which timezone was the phone set to?"
      width={760}
      onCancel={onClose}
      destroyOnHidden
      footer={
        <Space wrap>
          <Button onClick={onClose}>Close</Button>
          {flow.decidable && proposal?.timezone && (
            <>
              <Button icon={<CloseOutlined />} loading={decide.isPending} onClick={() => decide.mutate({ accept: false })}>
                Reject
              </Button>
              <Button
                type="primary"
                icon={<CheckOutlined />}
                loading={decide.isPending}
                onClick={() => decide.mutate({ accept: true }, { onSuccess: () => onUse(proposal.timezone) })}
              >
                Fill in {proposal.timezone}
              </Button>
            </>
          )}
        </Space>
      }
    >
      <div className="chat-assist">
        <p className="chat-small">
          Set now: <b>{current}</b>. Times in the export are the phone's clock; the timezone turns them into exact
          times. Nothing changes until you save the settings.
        </p>
        {!flow.runId && (
          <AskPanel
            flow={flow}
            label="Ask AI for a timezone"
            sends={
              <>
                The AI reads the messages that may say something about time or place (“it's 9 pm here”, flights,
                cities) and a spread of others for context. <b>What is sent:</b> those messages as written, with
                senders' names, up to about 24,000 characters. Local AI is the safer choice.
              </>
            }
          />
        )}
        {flow.runId && !r && <Spin />}
        {r && <RunView chat={chat} run={r} working={flow.working} onAgain={flow.reset} />}
        {decide.isError && <Alert type="error" showIcon title={decide.error.message} />}
      </div>
    </Modal>
  );
}

function RunView({ chat, run, working, onAgain }: { chat: ChatRef; run: AssistRun; working: boolean; onAgain: () => void }) {
  const p = run.proposal as TimezoneProposal | null;
  return (
    <>
      <RunHead chat={chat} run={run} working={working} onAgain={onAgain} />
      {run.checks.activity && <ActivityView a={run.checks.activity} />}
      {p && (
        <section aria-label="The AI's answer">
          <h3 className="chat-prof-h">AI's answer</h3>
          <p>
            {p.timezone ? (
              <>
                <b>{p.timezone}</b> <span className="muted">({p.confidence} confidence)</span>
              </>
            ) : (
              <span className="muted">The messages don't tell.</span>
            )}
          </p>
          {p.reasons.length > 0 && (
            <ul className="chat-assist-reasons" aria-label="Reasons">
              {p.reasons.map((x, i) => (
                <li key={i}>
                  <span className="num muted">message {x.seq}</span> {x.why}
                </li>
              ))}
            </ul>
          )}
          {p.other_zones.length > 0 && <p className="muted chat-small">Also possible: {p.other_zones.join(", ")}</p>}
        </section>
      )}
      <SentDetails run={run} what="messages as written" />
    </>
  );
}

/** Messages by hour of the shown time, as bars with their numbers (not colour alone). Worked out here, no AI. */
function ActivityView({ a }: { a: Activity }) {
  const max = Math.max(1, ...a.hours);
  return (
    <section aria-label="Messages by hour">
      <h3 className="chat-prof-h">Messages by hour of the day (as the export shows it)</h3>
      <ol className="chat-tz-hours">
        {a.hours.map((n, h) => (
          <li key={h} aria-label={`${hh(h)}: ${plural(n, "message")}`} title={`${hh(h)}: ${n}`}>
            <span className="chat-tz-bar" style={{ height: `${Math.round((n / max) * 100)}%` }} />
            <span className="chat-tz-h">{h % 6 === 0 ? h : ""}</span>
          </li>
        ))}
      </ol>
      {a.quiet_from == null ? (
        <p className="muted chat-small">Too few messages ({a.messages}) to tell the quiet hours.</p>
      ) : (
        <p className="chat-small">
          Quietest hours: {hh(a.quiet_from)}–{hh(a.quiet_from + 5)} ({Math.round((a.quiet_share ?? 0) * 100)}% of
          messages).{" "}
          {a.shift && Math.abs(a.shift) >= 3
            ? `People mostly sleep around 01:00–06:00; these quiet hours are about ${Math.abs(a.shift)} hours ${
                a.shift > 0 ? "earlier" : "later"
              }, so the clock may not be the senders' own time.`
            : "That fits people sleeping around 01:00–06:00 on this clock."}
        </p>
      )}
    </section>
  );
}
