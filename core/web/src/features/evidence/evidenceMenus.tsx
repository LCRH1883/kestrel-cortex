import {
  BranchesOutlined,
  CopyOutlined,
  DesktopOutlined,
  DownloadOutlined,
  ExportOutlined,
  FileOutlined,
  LinkOutlined,
  LockOutlined,
  ReadOutlined,
  SwapOutlined,
  UploadOutlined,
  DeleteOutlined,
} from "@caseorg/ui/icons";
import { fileUrl, type EvidenceRow } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { isDesktopApp, openInDefaultApp } from "../settings/desktopBridge";
import { canRead, readerLink, readingCopyName } from "./kinds";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { saveFile } from "../downloads/saveFile";
import { OPEN_NEW } from "../settings/newWindow";

export function setImportanceItem(onSelect: () => void, ready = true): ContextMenuItem {
  return { key: "importance", label: "Set importance…", onSelect, disabled: !ready };
}

type Notify = { success: (s: string) => unknown; error: (s: string) => unknown };

/** Copy text to the clipboard and say so ("Label copied"). */
export const copyText = (message: Notify, text: string, what = "Text") => sharedCopy(message, text, what);

/** An in-app path in a new tab. */
export const openInNewTab = (path: string) => window.open(path, "_blank", "noopener");

/** An absolute link to an in-app path, for pasting elsewhere. */
export const absolute = (path: string) => `${window.location.origin}${path}`;

/**
 * Right-click menu of one evidence row: the same routes as the row, its label link and the
 * details panel (reader, original, versions, privilege review, uses), plus copy.
 */
export function evidenceRowItems(
  code: string,
  r: EvidenceRow,
  a: {
    navigate: (to: string) => void;
    openTab: (tab: "details" | "review" | "uses" | "linked-cases") => void;
    linkEvidence: () => void;
    setImportance?: ContextMenuItem;
    message: Notify;
    /** Linked cases, for "Also use in"; the item is approved there as it is here. */
    linked?: { code: string; name: string }[];
    alsoUseIn?: (caseCode: string, name: string) => void;
    /** How many items "Also use in" acts on (the ticked rows, when this row is one of them). */
    pickedCount?: number;
    /** Copies of this evidence in another part of the case ("File as court document…"); the item stays evidence. */
    fileAs?: { key: string; label: string; onSelect: () => void }[];
    /** "Move to ▸": another case or the Inbox. The item stays evidence. */
    move?: {
      toCase: () => void;
      toInbox: () => void;
    };
    /** "Replace file…": a new current version from a chosen file. */
    replace?: () => void;
    /** "Delete…": to the Trash. */
    remove?: () => void;
  },
): ContextMenuItem[] {
  const url = evidenceUrl(code, r.label);
  const v = r.version;
  const items: ContextMenuItem[] = [
    { key: "open", label: r.version_count > 1 ? `Details and versions (${r.version_count})` : "Details", icon: <FileOutlined />, onSelect: () => a.openTab("details") },
    { key: "open-tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => openInNewTab(url) },
  ];
  if (v) {
    if (canRead(v))
      items.push({
        key: "reader",
        label: v.kind === "chat" ? "Open in Chats" : "Open in reader",
        icon: <ReadOutlined />,
        onSelect: () => a.navigate(readerLink(code, r.label, v)),
      });
    if (isDesktopApp()) items.push({
      key: "open-default-app",
      label: "Open in default app",
      icon: <DesktopOutlined />,
      onSelect: () => {
        const filename = v.original_name || `${r.label}.${v.kind === "pdf" ? "pdf" : "bin"}`;
        void openInDefaultApp({
          url: fileUrl(code, r.label, v.number),
          filename,
          editable: false,
        })
          .then(() => a.message.success(`Opened ${filename} in default app (read-only copy)`))
          .catch((err: unknown) =>
            a.message.error(err instanceof Error ? err.message : "Could not open file in default app"),
          );
      },
    });
    items.push({
      key: "original",
      label: "Open original",
      icon: <ExportOutlined />,
      onSelect: () => openInNewTab(fileUrl(code, r.label, v.number)),
    });
    if (v.extraction?.has_reading_copy)
      items.push({
        key: "reading",
        label: `Open ${readingCopyName(v)}`,
        icon: <ExportOutlined />,
        onSelect: () => openInNewTab(fileUrl(code, r.label, v.number, "reading")),
      });
    items.push({
      key: "download",
      label: "Download original",
      icon: <DownloadOutlined />,
      onSelect: () => saveFile(`${fileUrl(code, r.label, v.number)}&download=1`),
    });
  }
  items.push(
    { type: "divider" },
    ...(a.setImportance ? [a.setImportance] : []),
    { key: "link", label: "Link evidence…", icon: <LinkOutlined />, onSelect: a.linkEvidence },
    { key: "review", label: "Privilege and review", icon: <LockOutlined />, onSelect: () => a.openTab("review") },
    { key: "uses", label: "Where it is used", icon: <LinkOutlined />, onSelect: () => a.openTab("uses") },
    {
      key: "linked-cases",
      label: "Copies & linked cases",
      icon: <BranchesOutlined />,
      onSelect: () => a.openTab("linked-cases"),
    },
    ...(a.linked?.length
      ? [{
          key: "also-use",
          label: (a.pickedCount ?? 1) > 1 ? `Send copy of ${a.pickedCount} items to` : "Send copy to",
          icon: <BranchesOutlined />,
          children: a.linked.map((c) => ({
            key: `also-use-${c.code}`,
            label: `${c.code} · ${c.name}`,
            onSelect: () => a.alsoUseIn?.(c.code, c.name),
          })),
        }]
      : []),
    ...(a.fileAs ?? []).map((x) => ({ key: `file-${x.key}`, label: `${x.label}…`, onSelect: x.onSelect })),
    ...(a.move
      ? [
          {
            key: "move",
            label: "Move to",
            icon: <SwapOutlined />,
            children: [
              { key: "move-case", label: "Another case…", onSelect: a.move.toCase },
              { key: "move-inbox", label: "Inbox…", onSelect: a.move.toInbox },
            ],
          } as ContextMenuItem,
        ]
      : []),
    { type: "divider" },
    { key: "copy-label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(a.message, r.label, "Label") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, absolute(url), "Link") },
  );
  if (a.replace || a.remove) items.push({ type: "divider" });
  if (a.replace && v) items.push({ key: "replace", label: "Replace file…", icon: <UploadOutlined />, onSelect: a.replace });
  if (a.remove) items.push({ key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: a.remove });
  return items;
}
