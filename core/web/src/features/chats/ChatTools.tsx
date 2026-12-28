import { useState } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { GroupsModal } from "./groups/GroupsModal";
import { MentionsModal } from "./mentions/MentionsModal";
import type { ChatSourceSummary } from "./types";

/** What can be done with every chat of the case, for the page's ⋯ menu, and the windows it opens. */
export function useChatTools(code: string, sources: ChatSourceSummary[], selected?: string) {
  const [open, setOpen] = useState<"names" | "groups">();
  const readable = (s: ChatSourceSummary) => s.status === "ready" || s.status === "needs_review";
  const anchor = (sources.find((s) => s.label === selected && readable(s)) ?? sources.find(readable))?.label;
  const items: ContextMenuItem[] = [
    { key: "names", label: "Names in messages…", disabled: !sources.length, reason: "No chats in evidence yet", onSelect: () => setOpen("names") },
    { key: "groups", label: "Find copies and parts…", disabled: sources.length < 2, reason: "This needs two chats in evidence",
      onSelect: () => setOpen("groups") },
  ];
  const windows = <>
    {open === "groups" && <GroupsModal code={code} anchor={anchor} onClose={() => setOpen(undefined)} />}
    {open === "names" && <MentionsModal code={code} onClose={() => setOpen(undefined)} />}
  </>;
  return { items, windows };
}
