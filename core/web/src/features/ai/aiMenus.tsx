import {
  CheckOutlined,
  CloseOutlined,
  CopyOutlined,
  ExportOutlined,
  EyeOutlined,
  FileTextOutlined,
  LinkOutlined,
  MessageOutlined,
} from "@ant-design/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { AiQuestion, Snippet } from "./types";

type Copy = (text: string, what: string) => void;
const newTab = (url: string) => window.open(url, "_blank", "noopener");

/** A question (one AI run) in Recent questions. */
export function questionMenuItems(q: AiQuestion, a: { open: () => void; copy: Copy }): ContextMenuItem[] {
  return [
    { key: "open", label: "Open", icon: <MessageOutlined />, onSelect: a.open },
    { type: "divider" },
    { key: "copy-q", label: "Copy question", icon: <CopyOutlined />, onSelect: () => a.copy(q.question, "Question") },
    {
      key: "copy-a",
      label: "Copy answer",
      icon: <CopyOutlined />,
      disabled: !q.answer,
      reason: "This question has no answer",
      onSelect: () => a.copy(q.answer, "Answer"),
    },
  ];
}

/**
 * A snippet in AI Review. Approve and Reject save the annotations in the details panel, so they
 * apply only to the snippet open there.
 */
export function snippetMenuItems(
  s: Snippet,
  a: {
    open: () => void;
    isOpen: boolean;
    sourceUrl: string | null;
    go: (url: string) => void;
    snippetUrl: string;
    approve: () => void;
    reject: () => void;
    busy: boolean;
    copy: Copy;
  },
): ContextMenuItem[] {
  const reviewBlock = !a.isOpen ? "Open this snippet first: its details hold the edits that are saved with the review" : a.busy ? "Busy" : undefined;
  return [
    { key: "open", label: "Open details", icon: <EyeOutlined />, onSelect: a.open },
    {
      key: "source",
      label: "Open source in reader",
      icon: <FileTextOutlined />,
      disabled: !a.sourceUrl,
      reason: "This snippet has no source passage",
      onSelect: () => a.sourceUrl && a.go(a.sourceUrl),
    },
    {
      key: "source-tab",
      label: "Open source in new tab",
      icon: <ExportOutlined />,
      disabled: !a.sourceUrl,
      reason: "This snippet has no source passage",
      onSelect: () => a.sourceUrl && newTab(a.sourceUrl),
    },
    { type: "divider" },
    { key: "approve", label: "Approve", icon: <CheckOutlined />, disabled: !!reviewBlock, reason: reviewBlock, onSelect: a.approve },
    { key: "reject", label: "Reject", icon: <CloseOutlined />, disabled: !!reviewBlock, reason: reviewBlock, onSelect: a.reject },
    { type: "divider" },
    { key: "copy-quote", label: "Copy quote", icon: <CopyOutlined />, onSelect: () => a.copy(s.verbatim_text, "Quote") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => a.copy(window.location.origin + a.snippetUrl, "Link") },
  ];
}
