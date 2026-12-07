import {
  CheckSquareOutlined,
  CopyOutlined,
  ExportOutlined,
  FileSearchOutlined,
  LinkOutlined,
  MailOutlined,
} from "@ant-design/icons";
import type { App } from "antd";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { correspondenceUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import type { Attachment } from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

export type MessageInstance = ReturnType<typeof App.useApp>["message"];

/** Copy to the clipboard and say so. */
export const copyText = (message: MessageInstance, text: string, what = "Text") => sharedCopy(message, text, what);

const newTab = (url: string) => window.open(url, "_blank", "noopener");
const absolute = (url: string) => window.location.origin + url;

/** A message row (list or thread): open, open in a new tab, task, copy. */
export function messageMenuItems(
  code: string,
  m: { label: string; subject: string },
  a: { onOpen: () => void; onTask?: () => void; message: MessageInstance },
): ContextMenuItem[] {
  const url = correspondenceUrl(code, m.label);
  return [
    { key: "open", label: "Open", icon: <MailOutlined />, onSelect: a.onOpen },
    { key: "tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => newTab(url) },
    ...(a.onTask
      ? [{ type: "divider" } as const, { key: "task", label: "Task…", icon: <CheckSquareOutlined />, onSelect: a.onTask }]
      : []),
    { type: "divider" },
    {
      key: "subject",
      label: "Copy subject",
      icon: <CopyOutlined />,
      disabled: !m.subject,
      reason: "This message has no subject",
      onSelect: () => copyText(a.message, m.subject, "Subject"),
    },
    { key: "label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(a.message, m.label, "Label") },
    { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, absolute(url), "Link") },
  ];
}

/** Where an attachment opens: the reader for a PDF, the message for an email, else its evidence details. */
export function attachmentUrl(code: string, a: Attachment) {
  if (a.kind === "pdf") return readerUrl(code, a.label, a.version);
  if (a.kind === "email") return correspondenceUrl(code, a.label);
  return evidenceUrl(code, a.label);
}

/** An attachment row: open, open in a new tab, evidence details, copy. */
export function attachmentMenuItems(
  code: string,
  att: Attachment,
  a: { onOpen: () => void; onDetails: () => void; message: MessageInstance },
): ContextMenuItem[] {
  const url = attachmentUrl(code, att);
  return [
    { key: "open", label: "Open", icon: <ExportOutlined />, onSelect: a.onOpen },
    { key: "tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => newTab(url) },
    ...(att.kind === "email"
      ? []
      : [{ key: "details", label: "Evidence details", icon: <FileSearchOutlined />, onSelect: a.onDetails }]),
    { type: "divider" },
    { key: "name", label: "Copy file name", icon: <CopyOutlined />, onSelect: () => copyText(a.message, att.filename, "File name") },
    { key: "label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(a.message, att.label, "Label") },
    { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, absolute(url), "Link") },
  ];
}
