import { CopyOutlined, DeleteOutlined, DownloadOutlined, ExportOutlined, FolderOpenOutlined, LinkOutlined } from "@ant-design/icons";
import { apiUrl } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";

type Copy = (text: string, what: string) => void;

/** Start a download of a server URL (the same link the row's Download uses). */
function download(href: string, filename: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/** A saved backup snapshot: Download and Delete, as on the row. */
export function backupMenuItems(
  b: { id: number; status: "ok" | "failed"; available: boolean; filename: string; sha256: string },
  a: { remove: () => void; copy: Copy; busy: boolean },
): ContextMenuItem[] {
  const blocked = b.status !== "ok" ? "This backup failed" : !b.available ? "The archive is no longer on disk" : undefined;
  return [
    {
      key: "download",
      label: "Download",
      icon: <DownloadOutlined />,
      disabled: !!blocked,
      reason: blocked,
      onSelect: () => download(apiUrl(`settings/backups/${b.id}/download`), b.filename),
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
    { key: "tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    { type: "divider" },
    { key: "copy-code", label: "Copy code", icon: <CopyOutlined />, onSelect: () => a.copy(code, "Code") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => a.copy(window.location.origin + url, "Link") },
  ];
}
