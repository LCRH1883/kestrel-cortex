import {
  CheckOutlined,
  CloseOutlined,
  CopyOutlined,
  DeleteOutlined,
  ExportOutlined,
  EyeOutlined,
  FileTextOutlined,
  LinkOutlined,
  MessageOutlined,
  StopOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { AiProfile, AiQuestion, McpToken, Snippet } from "./types";

type Copy = (text: string, what: string) => void;
const newTab = (url: string) => window.open(url, "_blank", "noopener");

/** An AI profile row: the Probe and Delete buttons shown under the selected profile. */
export function profileMenuItems(
  p: AiProfile,
  a: { select: () => void; probe: () => void; remove: () => void; copy: Copy; busy: boolean },
): ContextMenuItem[] {
  return [
    { key: "open", label: "Select", icon: <EyeOutlined />, onSelect: a.select },
    { key: "probe", label: "Probe", icon: <ThunderboltOutlined />, onSelect: a.probe },
    { type: "divider" },
    { key: "copy-name", label: "Copy name", icon: <CopyOutlined />, onSelect: () => a.copy(p.name, "Name") },
    { key: "copy-model", label: "Copy model ID", icon: <CopyOutlined />, onSelect: () => a.copy(p.model_id, "Model ID") },
    { type: "divider" },
    { key: "delete", label: "Delete", icon: <DeleteOutlined />, danger: true, disabled: a.busy, reason: "Busy", onSelect: a.remove },
  ];
}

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

/** An MCP token row. Revoke is the row's stop icon. */
export function tokenMenuItems(t: McpToken, a: { revoke: () => void; copy: Copy }): ContextMenuItem[] {
  return [
    { key: "copy-name", label: "Copy name", icon: <CopyOutlined />, onSelect: () => a.copy(t.name, "Name") },
    { type: "divider" },
    {
      key: "revoke",
      label: "Revoke token",
      icon: <StopOutlined />,
      danger: true,
      disabled: !t.active,
      reason: "Already revoked",
      onSelect: a.revoke,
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
