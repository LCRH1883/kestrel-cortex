import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { useAiHere } from "../ai/aiHere";
import { GroupsModal } from "./groups/GroupsModal";
import { MentionsModal } from "./mentions/MentionsModal";
import { MatchesModal } from "./profiles/MatchesModal";
import type { ChatRef } from "./api";
import type { ChatDetail } from "./types";

/** A job that needs the chat's Settings form (its answer fills the form, which you then save). */
export type SettingsJob = { kind: "format" | "timezone"; seq: number };
type Window = "names" | "groups" | "matches" | null;

/**
 * The AI jobs of Chats, offered in the ✦ AI view of the right panel (AI in context): translate, how to read this
 * chat, its time zone, the same person in other chats, copies and parts, and names of the case's people. Each opens
 * the window or panel it always used, which says what would be sent before anything goes to an AI.
 */
export function useChatAiJobs({
  code,
  detail,
  chat,
  showTab,
}: {
  code: string;
  detail: ChatDetail | undefined;
  chat: ChatRef;
  /** Show one of the panel's own tabs (and uncover it). */
  showTab: (tab: string) => void;
}) {
  const [settingsJob, setSettingsJob] = useState<SettingsJob | null>(null);
  const [open, setOpen] = useState<Window>(null);
  const label = detail?.label;
  const people = detail?.participants?.length ?? 0;

  const settings = (kind: SettingsJob["kind"]) => {
    setSettingsJob((prev) => ({ kind, seq: (prev?.seq ?? 0) + 1 }));
    showTab("settings");
  };
  const job = (text: string, onClick: () => void, title?: string) => (
    <Button size="small" onClick={onClick} title={title}>
      {text}
    </Button>
  );

  useAiHere(
    {
      selection: label ? { labels: [label], title: "This chat" } : undefined,
      jobsTitle: label ? `For ${label}` : "For the chats of this case",
      jobs: (
        <>
          {label && job("Translate…", () => showTab("translation"), "Add a translation under the messages")}
          {label && job("How to read this chat…", () => settings("format"), "Work out the export's format")}
          {label && job("Work out the time zone…", () => settings("timezone"), "Suggest the phone's time zone")}
          {label && people > 0 && job("Same person in other chats…", () => setOpen("matches"))}
          {label && job("Copies and parts of this chat…", () => setOpen("groups"))}
          {job("Names of the case's people…", () => setOpen("names"), "People of the case named in messages")}
          <p className="ait-jobs-note">Each says what would be sent before you ask. Nothing changes until you accept it.</p>
        </>
      ),
    },
    [code, label, people],
  );

  const close = () => setOpen(null);
  const windows: ReactNode = (
    <>
      {open === "names" && <MentionsModal code={code} onClose={close} />}
      {open === "groups" && label && <GroupsModal code={code} anchor={label} onClose={close} />}
      {open === "matches" && label && <MatchesModal chat={chat} onClose={close} />}
    </>
  );
  return { windows, settingsJob, takeSettingsJob: () => setSettingsJob(null) };
}
