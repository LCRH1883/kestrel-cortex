import {
  CopyOutlined,
  DownloadOutlined,
  ExportOutlined,
  FileOutlined,
  HistoryOutlined,
  LinkOutlined,
  LockOutlined,
  ReadOutlined,
} from "@ant-design/icons";
import { fileUrl, type EvidenceRow } from "@caseorg/api-client/api";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { READABLE, readerLink } from "./kinds";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";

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
  a: { navigate: (to: string) => void; openTab: (tab: "details" | "review" | "uses") => void; message: Notify },
): ContextMenuItem[] {
  const url = evidenceUrl(code, r.label);
  const v = r.version;
  const items: ContextMenuItem[] = [
    { key: "open", label: "Open", icon: <FileOutlined />, onSelect: () => a.navigate(url) },
    { key: "open-tab", label: "Open in new tab", icon: <ExportOutlined />, onSelect: () => openInNewTab(url) },
  ];
  if (v) {
    if (READABLE.has(v.kind))
      items.push({
        key: "reader",
        label: "Open in reader",
        icon: <ReadOutlined />,
        onSelect: () => a.navigate(readerLink(code, r.label, v.number, v.kind)),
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
        label: "Open OCR reading copy",
        icon: <ExportOutlined />,
        onSelect: () => openInNewTab(fileUrl(code, r.label, v.number, "reading")),
      });
    items.push({
      key: "download",
      label: "Download original",
      icon: <DownloadOutlined />,
      onSelect: () => window.location.assign(`${fileUrl(code, r.label, v.number)}&download=1`),
    });
  }
  items.push(
    { type: "divider" },
    {
      key: "versions",
      label: r.version_count > 1 ? `Versions (${r.version_count})` : "Versions",
      icon: <HistoryOutlined />,
      onSelect: () => a.openTab("details"),
    },
    { key: "review", label: "Privilege and review", icon: <LockOutlined />, onSelect: () => a.openTab("review") },
    { key: "uses", label: "Where it is used", icon: <LinkOutlined />, onSelect: () => a.openTab("uses") },
    { type: "divider" },
    { key: "copy-label", label: "Copy label", icon: <CopyOutlined />, onSelect: () => copyText(a.message, r.label, "Label") },
    { key: "copy-link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copyText(a.message, absolute(url), "Link") },
  );
  return items;
}
