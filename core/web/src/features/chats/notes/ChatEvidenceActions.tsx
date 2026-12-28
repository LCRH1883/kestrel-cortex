import { CalendarOutlined, PaperClipOutlined } from "@caseorg/ui/icons";
import { usePassageTools } from "@caseorg/viewers/source/passageTools";
import { Button } from "antd";
import type { ReactNode } from "react";
import type { NoteKind } from "./NoteDialogs";

type EvidenceKind = Extract<NoteKind, "evidence" | "flag" | "proposition" | "event">;

export interface ChatEvidenceAction {
  key: EvidenceKind;
  label: string;
  icon: ReactNode;
  onSelect: () => void;
}

export function useChatEvidenceActions() {
  const tools = usePassageTools();
  return (open: (kind: EvidenceKind) => void): ChatEvidenceAction[] => {
    const actions: ChatEvidenceAction[] = [
      { key: "evidence", label: "Link to claim or proposition…", icon: <PaperClipOutlined />, onSelect: () => open("evidence") },
    ];
    for (const { key, label, icon } of tools?.items ?? []) {
      if (key === "flag" || key === "proposition" || key === "event") {
        actions.push({ key, label, icon, onSelect: () => open(key) });
      }
    }
    if (!actions.some(({ key }) => key === "event")) {
      actions.push({ key: "event", label: "Make an event…", icon: <CalendarOutlined />, onSelect: () => open("event") });
    }
    return actions;
  };
}

export function ChatEvidenceButtons({ actions }: { actions: (Omit<ChatEvidenceAction, "key"> & { key: string })[] }) {
  return actions.map(({ key, label, icon, onSelect }) => (
    <Button key={key} size="small" icon={<span aria-hidden>{icon}</span>} onClick={onSelect}>
      {label}
    </Button>
  ));
}
