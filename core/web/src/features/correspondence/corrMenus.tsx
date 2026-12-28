import {
  CheckSquareOutlined,
  CopyOutlined,
  DeleteOutlined,
  DesktopOutlined,
  ExportOutlined,
  FileSearchOutlined,
  FolderAddOutlined,
  LinkOutlined,
  MailOutlined,
  RollbackOutlined,
} from "@caseorg/ui/icons";
import type { App } from "antd";
import { fileUrl } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { correspondenceUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { openInDefaultApp } from "../settings/desktopBridge";
import type { Attachment } from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { OPEN_NEW } from "../settings/newWindow";

export type MessageInstance = ReturnType<typeof App.useApp>["message"];

/** Copy to the clipboard and say so. */
export const copyText = (message: MessageInstance, text: string, what = "Text") => sharedCopy(message, text, what);

const newTab = (url: string) => window.open(url, "_blank", "noopener");
const absolute = (url: string) => window.location.origin + url;

interface EditActions {
  /** "Send to ▸" (useSendTo): court documents, calendar, task, evidence. Replaces Convert to evidence. */
  sendTo?: ContextMenuItem;
  onMarkEvidence?: () => void;
  onRemove?: () => void;
  onDelete?: () => void;
}

/** Send to (or Convert to evidence), Remove from case and Delete, when the caller offers them (useCorrActions). */
function editItems(a: EditActions): ContextMenuItem[] {
  const out: ContextMenuItem[] = [];
  if (a.sendTo) out.push(a.sendTo);
  else if (a.onMarkEvidence)
    out.push({ key: "mark-evidence", label: "Convert to evidence…", icon: <FolderAddOutlined />, onSelect: a.onMarkEvidence });
  if (a.onRemove)
    out.push({ key: "remove", label: "Remove from case…", icon: <RollbackOutlined />, onSelect: a.onRemove });
  if (a.onDelete) {
    if (out.length) out.push({ type: "divider" });
    out.push({ key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: a.onDelete });
  }
  return out;
}

const withDivider = (items: ContextMenuItem[]): ContextMenuItem[] => (items.length ? [{ type: "divider" }, ...items] : []);

/** A message row (list or thread): open, open in a new tab, task, copy, mark as evidence, delete. */
export function messageMenuItems(
  code: string,
  m: { label: string; subject: string },
  a: EditActions & { onOpen: () => void; onTask?: () => void; message: MessageInstance },
): ContextMenuItem[] {
  const url = correspondenceUrl(code, m.label);
  return [
    { key: "open", label: "Open", icon: <MailOutlined />, onSelect: a.onOpen },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => newTab(url) },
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
    ...withDivider(editItems(a)),
  ];
}

/** Where an attachment opens: the reader for a PDF, the message for an email, else its evidence details. */
export function attachmentUrl(code: string, a: Attachment) {
  if (a.kind === "pdf") return readerUrl(code, a.label, a.version);
  if (a.kind === "email") return correspondenceUrl(code, a.label);
  return evidenceUrl(code, a.label);
}

/** An attachment row: open, open in a new tab, evidence details, copy, mark as evidence, delete. */
export function attachmentMenuItems(
  code: string,
  att: Attachment,
  a: EditActions & {
    onOpen: () => void;
    onDetails: () => void;
    message: MessageInstance;
    letterAction?: { label: string; onSelect: () => void };
  },
): ContextMenuItem[] {
  const url = attachmentUrl(code, att);
  return [
    { key: "open", label: "Open", icon: <ExportOutlined />, onSelect: a.onOpen },
    {
      key: "open-default-app",
      label: "Open in default app",
      icon: <DesktopOutlined />,
      onSelect: () => {
        const filename = att.filename || `${att.label}.bin`;
        void openInDefaultApp({
          url: fileUrl(code, att.label, att.version),
          filename,
          editable: false,
        })
          .then(() => a.message.success(`Opened ${filename} in default app (read-only copy)`))
          .catch((err: unknown) =>
            a.message.error(err instanceof Error ? err.message : "Could not open file in default app"),
          );
      },
    },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => newTab(url) },
    ...(a.letterAction ? [{ key: "letter", ...a.letterAction }] : []),
    ...(att.kind === "email"
      ? []
      : [{ key: "details", label: "File details", icon: <FileSearchOutlined />, onSelect: a.onDetails }]),
    { type: "divider" },
    { key: "name", label: "Copy file name", icon: <CopyOutlined />, onSelect: () => copyText(a.message, att.filename, "File name") },
    { key: "label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(a.message, att.label, "Label") },
    { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, absolute(url), "Link") },
    ...withDivider(editItems(a)),
  ];
}
