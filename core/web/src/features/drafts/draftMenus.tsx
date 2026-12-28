import {
  CopyOutlined,
  DesktopOutlined,
  DownloadOutlined,
  EditOutlined,
  ExportOutlined,
  FilePdfOutlined,
  FileTextOutlined,
  FileWordOutlined,
  InboxOutlined,
  LinkOutlined,
  UndoOutlined,
} from "@caseorg/ui/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { draftUrl } from "@caseorg/ui/links/urls";
import { draftsApi, type DraftRow } from "./draftsApi";
import { saveFile } from "../downloads/saveFile";
import { OPEN_NEW } from "../settings/newWindow";

const READ_ONLY = "Read-only while a source is not permitted here";

export interface DraftMenuActions {
  open: () => void;
  openInDefaultApp?: () => void;
  rename: () => void;
  archive: () => void;
  restore: () => void;
  copy: (text: string, what: string) => void;
  /** An archive or restore is in flight. */
  busy: boolean;
}

/** The context menu of one row in the notes list (live or archived). */
export function draftMenuItems(code: string, row: DraftRow, a: DraftMenuActions): ContextMenuItem[] {
  const word = row.format === "docx";
  const url = draftUrl(code, row.id);
  const rev = row.head_revision;
  const exportBlock = row.restricted ? READ_ONLY : !rev ? "Nothing saved yet" : undefined;
  const items: ContextMenuItem[] = [
    { key: "open", label: "Open", icon: word ? <FileWordOutlined /> : <FileTextOutlined />, onSelect: a.open },
    ...(a.openInDefaultApp
      ? [
          {
            key: "open-default-app",
            label: word ? "Open & edit in default app (Word)" : "Open & edit in default app",
            icon: <DesktopOutlined />,
            disabled: !!exportBlock,
            reason: exportBlock,
            onSelect: a.openInDefaultApp,
          },
        ]
      : []),
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    { type: "divider" },
    { key: "rename", label: "Rename", icon: <EditOutlined />, disabled: row.restricted, reason: READ_ONLY, onSelect: a.rename },
    row.archived_at
      ? { key: "restore", label: "Restore to list", icon: <UndoOutlined />, disabled: row.restricted || a.busy, reason: row.restricted ? READ_ONLY : "Busy", onSelect: a.restore }
      : { key: "archive", label: "Archive…", icon: <InboxOutlined />, disabled: row.restricted || a.busy, reason: row.restricted ? READ_ONLY : "Busy", onSelect: a.archive },
    { type: "divider" },
    {
      key: "download",
      label: word ? "Download .docx" : "Download .md",
      icon: <DownloadOutlined />,
      disabled: !!exportBlock,
      reason: exportBlock,
      onSelect: () => rev && saveFile(draftsApi.downloadUrl(code, row.id, rev)),
    },
  ];
  if (!word) {
    items.push({
      key: "pdf",
      label: "Export PDF",
      icon: <FilePdfOutlined />,
      disabled: !!exportBlock,
      reason: exportBlock,
      onSelect: () => saveFile(draftsApi.exportPdfUrl(code, row.id)),
    });
  }
  items.push(
    { type: "divider" },
    { key: "copy-title", label: "Copy title", icon: <CopyOutlined />, onSelect: () => a.copy(row.title, "Title") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => a.copy(window.location.origin + url, "Link") },
  );
  return items;
}

/**
 * "Rename": open the note and put the cursor in its title field (the title is renamed there and
 * saved with the note, as when typed directly). Waits for the note's editor to mount.
 */
export function focusTitleOf(id: number) {
  const started = performance.now();
  const tick = () => {
    const input = document.querySelector<HTMLInputElement>(
      `.draft-editor[data-draft="${id}"] input.u4-title:not([disabled]):not([readonly])`,
    );
    if (input) {
      input.focus();
      input.select();
    } else if (performance.now() - started < 5000) {
      requestAnimationFrame(tick);
    }
  };
  requestAnimationFrame(tick);
}
