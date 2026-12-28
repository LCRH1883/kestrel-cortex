import { CheckCircleOutlined, CopyOutlined, DeleteOutlined, DownloadOutlined, ExportOutlined, FolderOpenOutlined, HistoryOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { apiUrl } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { saveFile } from "../downloads/saveFile";
import { OPEN_NEW } from "./newWindow";

type Copy = (text: string, what: string) => void;

/** A saved backup snapshot: Check, Restore (only where it is offered), Download and Delete. */
export function backupMenuItems(
  b: { id: number; status: "ok" | "failed"; available: boolean; filename: string; sha256: string },
  a: { check: () => void; restore?: () => void; remove: () => void; copy: Copy; busy: boolean },
): ContextMenuItem[] {
  const blocked = b.status !== "ok" ? "This backup failed" : !b.available ? "The archive is no longer on disk" : undefined;
  return [
    { key: "check", label: "Check this backup…", icon: <CheckCircleOutlined />, disabled: !!blocked, reason: blocked, onSelect: a.check },
    ...(a.restore
      ? [{ key: "restore", label: "Restore…", icon: <HistoryOutlined />, disabled: !!blocked, reason: blocked, onSelect: a.restore }]
      : []),
    {
      key: "download",
      label: "Download",
      icon: <DownloadOutlined />,
      disabled: !!blocked,
      reason: blocked,
      onSelect: () => saveFile(apiUrl(`settings/backups/${b.id}/download`)),
    },
    { type: "divider" },
    { key: "copy-name", label: "Copy file name", icon: <CopyOutlined />, onSelect: () => a.copy(b.filename, "File name") },
    {
      key: "copy-sha",
      label: "Copy SHA-256",
      icon: <CopyOutlined />,
      disabled: !b.sha256,
      reason: "No checksum recorded",
      onSelect: () => a.copy(b.sha256, "SHA-256"),
    },
    { type: "divider" },
    { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, disabled: a.busy, reason: "Busy", onSelect: a.remove },
  ];
}

/** A synthetic demo proceeding: open it (its code links there) or copy its code. */
export function demoProceedingMenuItems(code: string, a: { open: () => void; copy: Copy }): ContextMenuItem[] {
  const url = `/c/${code}`;
  return [
    { key: "open", label: "Open", icon: <FolderOpenOutlined />, onSelect: a.open },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    { type: "divider" },
    { key: "copy-code", label: "Copy code", icon: <CopyOutlined />, onSelect: () => a.copy(code, "Code") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => a.copy(window.location.origin + url, "Link") },
  ];
}
