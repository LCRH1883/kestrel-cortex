import { CheckOutlined, CloseOutlined, EditOutlined } from "@caseorg/ui/icons";
import { App as AntApp, Alert, Button, Modal, Space, Spin } from "antd";
import { useEffect } from "react";
import { useDecideAssist, usePreview, useSaveSettings, type ChatRef } from "../api";
import type { AssistRun, ChatDetail, ProfileSpec } from "../types";
import { AskPanel, RunHead, SentDetails, useAssistFlow } from "./AssistParts";
import { ProfileReport } from "./ProfileReport";
import "./profiles.css";

/**
 * Ask an AI to propose how this chat is read (plan §5.6). Only a masked sample is sent; the proposal is run over
 * the whole file by the app's own parser and shown next to the current rules before anyone decides.
 * Accepting keeps it as your copy of a format (marked as proposed by AI); nothing changes until then.
 */
export function AssistModal({
  chat,
  detail,
  onClose,
  onEdit,
}: {
  chat: ChatRef;
  detail: ChatDetail;
  onClose: () => void;
  onEdit: (key: string) => void;
}) {
  const { message } = AntApp.useApp();
  const flow = useAssistFlow(chat, "format_profile");
  const decide = useDecideAssist(chat, flow.runId);
  const use = useSaveSettings(chat);
  const r = flow.run;

  const accept = (then: "use" | "edit") =>
    decide.mutate(
      { accept: true },
      {
        onSuccess: ({ profile }) => {
          if (!profile) return;
          if (then === "edit") return onEdit(profile.key);
          use.mutate(
            { profile_key: profile.key },
            {
              onSuccess: () => {
                message.success(`Saved as “${profile.label}”. Re-reading the chat with it.`);
                onClose();
              },
            },
          );
        },
      },
    );

  return (
    <Modal
      open
      title="Ask AI how to read this chat"
      width={1120}
      onCancel={onClose}
      destroyOnHidden
      footer={
        <Space wrap>
          <Button onClick={onClose}>Close</Button>
          {flow.decidable && (
            <>
              <Button icon={<CloseOutlined />} loading={decide.isPending} onClick={() => decide.mutate({ accept: false })}>
                Reject
              </Button>
              <Button icon={<EditOutlined />} disabled={decide.isPending} onClick={() => accept("edit")}>
                Accept and change…
              </Button>
              <Button
                type="primary"
                icon={<CheckOutlined />}
                disabled={detail.pending}
                loading={decide.isPending || use.isPending}
                onClick={() => accept("use")}
              >
                Accept and re-read this chat
              </Button>
            </>
          )}
        </Space>
      }
    >
      {!flow.runId && (
        <AskPanel
          flow={flow}
          sends={
            <>
              The AI proposes rules (a format); the app's own parser then reads the whole file with them and shows the
              checks next to the current rules. The AI never writes or changes messages. <b>What is sent:</b> the first
              lines of the file and lines the current rules can't read, with every letter shown as “a” and every digit
              as “9”. Only format words (month names, a.m./p.m., fixed labels) stay as written.
            </>
          }
        />
      )}
      {flow.runId && !r && <Spin />}
      {r && <RunView chat={chat} detail={detail} run={r} working={flow.working} onAgain={flow.reset} />}
      {decide.isError && <Alert type="error" showIcon title={decide.error.message} />}
      {use.isError && <Alert type="error" showIcon title={use.error.message} />}
    </Modal>
  );
}

function RunView({
  chat,
  detail,
  run,
  working,
  onAgain,
}: {
  chat: ChatRef;
  detail: ChatDetail;
  run: AssistRun;
  working: boolean;
  onAgain: () => void;
}) {
  const current = usePreview(chat);
  const proposed = usePreview(chat);
  const settings = {
    timezone: detail.timezone,
    date_order: detail.date_order,
    self_name: detail.self_name,
    member_name: detail.member_name,
  };
  const ready = run.status === "done" && !!run.proposal && run.outcome !== "invalid";
  useEffect(() => {
    if (!ready) return;
    current.mutate({ ...settings, full: true });
    proposed.mutate({ ...settings, spec: run.proposal as ProfileSpec, full: true });
  }, [ready, run.run_id]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="chat-assist">
      <RunHead chat={chat} run={run} working={working} onAgain={onAgain} />
      {run.reason && (
        <p>
          <b>The AI's reason:</b> {run.reason}
          {run.base_key && <span className="muted"> (starting from {run.base_key})</span>}
        </p>
      )}
      {ready && (
        <div className="chat-assist-cols">
          <section aria-label="The current rules">
            <h3 className="chat-prof-h">Now: {run.checks.current_key || "detected"}</h3>
            <ProfileReport result={current.data} pending={current.isPending} error={current.error?.message} />
          </section>
          <section aria-label="The AI's proposal">
            <h3 className="chat-prof-h">AI proposal</h3>
            <ProfileReport result={proposed.data} pending={proposed.isPending} error={proposed.error?.message} />
          </section>
        </div>
      )}
      <SentDetails run={run} what="masked" />
    </div>
  );
}
