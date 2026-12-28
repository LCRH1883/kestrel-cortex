import {
  CheckCircleOutlined,
  CheckSquareOutlined,
  CommentOutlined,
  CopyOutlined,
  DeleteOutlined,
  EditOutlined,
  ExportOutlined,
  FileTextOutlined,
  LinkOutlined,
  PlusOutlined,
  ReadOutlined,
  RedoOutlined,
  UserAddOutlined,
} from "@caseorg/ui/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useNavigate } from "react-router-dom";
import { refreshPassageLinks } from "@caseorg/viewers/pdf/passageLinks";
import type { ReactNode } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { SourceComment } from "@caseorg/viewers/pdf/PdfReader";
import { deleteUse, readerHref, targetHref, type EvidenceUse } from "@caseorg/viewers/pdf/types";
import { absolute, copyText, openInNewTab } from "../evidence/evidenceMenus";
import { NEW_PLACE } from "../settings/newWindow";

/** The same passage actions in Evidence and every reader tab. */
export function usePassageMenu(code: string, from?: string) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  function remove(use: EvidenceUse) {
    if (!use.can_delete || from) return;
    const targets = [use.claim, use.proposition?.local_id].filter(Boolean).join(" and ");
    modal.confirm({
      title: `Unlink this passage from ${targets}?`,
      content: `The passage stays in ${use.label} v${use.version}. Other links stay in place.`,
      okText: "Unlink",
      onOk: async () => {
        try {
          await deleteUse(code, use.id);
          message.success(`Passage unlinked from ${targets}`);
        } catch (error) {
          message.error(error instanceof Error ? error.message : "Could not remove the link.");
        }
        await refreshPassageLinks(qc, code, use);
      },
    });
  }
  return (group: EvidenceUse[], onOpen?: () => void) =>
    evidenceUseItems(code, group, { navigate, message, onOpen, from, remove });
}

type Notify = Parameters<typeof copyText>[0];

/**
 * Menu of one linked passage (one or more evidence uses of the same passage): open the passage,
 * open what it is linked to, copy its quote or link. `onOpen` opens the passage in place when
 * the list sits inside the reader; otherwise the reader is navigated to.
 */
function evidenceUseItems(
  code: string,
  group: EvidenceUse[],
  a: { navigate: (to: string) => void; message: Notify; onOpen?: () => void; from?: string; remove: (use: EvidenceUse) => void },
): ContextMenuItem[] {
  const u = group[0];
  const passage = readerHref(code, u.label, u.version, u.page_start, u.anchor_id)
    + (a.from ? `&from=${encodeURIComponent(a.from)}` : "");
  const items: ContextMenuItem[] = [
    {
      key: "open",
      label: "Open passage",
      icon: <ReadOutlined />,
      onSelect: () => (a.onOpen ? a.onOpen() : a.navigate(passage)),
    },
    { key: "open-tab", label: `Open passage in new ${NEW_PLACE}`, icon: <ExportOutlined />, onSelect: () => openInNewTab(passage) },
    { type: "divider" },
  ];
  const targets = [...new Map(group.map((g) => [g.target, g])).values()];
  for (const g of targets) {
    items.push({ key: `t-${g.target}`, label: `Open ${g.target}`, icon: <LinkOutlined />, onSelect: () => a.navigate(targetHref(code, g)) });
  }
  if (targets.length === 1)
    items.push({
      key: "t-tab",
      label: `Open ${u.target} in new ${NEW_PLACE}`,
      icon: <ExportOutlined />,
      onSelect: () => openInNewTab(targetHref(code, u)),
    });
  items.push({ type: "divider" });
  if (u.quote)
    items.push({ key: "copy-quote", label: "Copy quote", icon: <CopyOutlined />, onSelect: () => copyText(a.message, u.quote, "Quote") });
  items.push({
    key: "copy-link",
    label: "Copy link to passage",
    icon: <LinkOutlined />,
    onSelect: () => copyText(a.message, absolute(passage), "Link"),
  });
  const removable = a.from ? [] : group.filter((use) => use.can_delete);
  if (removable.length) {
    items.push({ type: "divider" });
    for (const use of removable) {
      items.push({
        key: `unlink-${use.id}`,
        label: `Unlink passage from ${use.target}…`,
        icon: <DeleteOutlined />,
        onSelect: () => a.remove(use),
      });
    }
  }
  return items;
}

/** Menu of one comment in the reader: the same actions as its row buttons, then copy, then delete. */
export function commentMenuItems(
  c: SourceComment,
  a: {
    message: Notify;
    navigate: (to: string) => void;
    jump: () => void;
    edit: () => void;
    setResolved: (resolved: boolean) => void;
    saveAsNote: () => void;
    turnIntoTask: () => void;
    confirmDelete: () => void;
  },
): ContextMenuItem[] {
  const items: ContextMenuItem[] = [];
  if (c.anchor.page_start || c.anchor.quote || c.anchor.description)
    items.push({ key: "jump", label: "Go to passage", icon: <ReadOutlined />, onSelect: a.jump });
  items.push(
    { key: "edit", label: "Edit", icon: <EditOutlined />, onSelect: a.edit },
    c.resolved
      ? { key: "reopen", label: "Reopen", icon: <RedoOutlined />, onSelect: () => a.setResolved(false) }
      : { key: "resolve", label: "Mark resolved", icon: <CheckCircleOutlined />, onSelect: () => a.setResolved(true) },
    c.saved_note_url
      ? { key: "note", label: "Open note", icon: <FileTextOutlined />, onSelect: () => a.navigate(c.saved_note_url!) }
      : { key: "note", label: "Save as note", icon: <FileTextOutlined />, onSelect: a.saveAsNote },
    { key: "task", label: "Turn into task", icon: <CheckSquareOutlined />, onSelect: a.turnIntoTask },
    { type: "divider" },
    { key: "copy", label: "Copy comment", icon: <CopyOutlined />, onSelect: () => copyText(a.message, c.body, "Comment") },
  );
  const quote = c.anchor.quote;
  if (quote) items.push({ key: "copy-quote", label: "Copy quote", icon: <CopyOutlined />, onSelect: () => copyText(a.message, quote, "Quote") });
  items.push(
    { type: "divider" },
    { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: a.confirmDelete },
  );
  return items;
}

/**
 * The viewer's own selection actions, as a menu for selected text in the document. The viewers
 * show these as buttons in their selection bar; the menu presses the same (enabled, visible)
 * buttons, so nothing about anchoring or saving is duplicated here. Returns [] when nothing in
 * `root` is selected, so the browser's own menu shows instead.
 */
export function selectionMenuItems(
  root: HTMLElement | null,
  message: Notify,
  extra: { newName?: (text: string) => void } = {},
): ContextMenuItem[] {
  const sel = window.getSelection();
  if (!root || !sel || sel.isCollapsed || !sel.rangeCount) return [];
  const range = sel.getRangeAt(0);
  if (!root.contains(range.commonAncestorContainer)) return [];
  const text = sel.toString();
  const press = (names: string[]) => {
    const found = Array.from(root.querySelectorAll<HTMLButtonElement>("button:not([disabled])")).find(
      (b) =>
        b.getClientRects().length > 0 &&
        names.some((n) => b.getAttribute("aria-label") === n || b.textContent?.trim() === n),
    );
    return found ? () => found.click() : undefined;
  };
  const items: ContextMenuItem[] = [];
  const add = (key: string, label: string, icon: ReactNode, names: string[]) => {
    const onSelect = press(names);
    if (onSelect) items.push({ key, label, icon, onSelect });
  };
  // The app's own action for a selection (for example "Add as pleading paragraph") comes first.
  const own = Array.from(root.querySelectorAll<HTMLButtonElement>("button[data-selection-action]:not([disabled])")).find(
    (b) => b.getClientRects().length > 0,
  );
  if (own?.textContent?.trim()) items.push({ key: "own", label: own.textContent.trim(), icon: <PlusOutlined />, onSelect: () => own.click() });
  add("comment", "Comment…", <CommentOutlined />, ["Comment on passage"]);
  add("link", "Link to claim…", <LinkOutlined />, ["Link to claim"]);
  // Passage tools label themselves: New event reads "Add to this event" while the reader's event form is open.
  for (const key of ["event", "existing", "flag", "proposition"]) {
    const button = root.querySelector<HTMLButtonElement>(`button[data-passage-tool="${key}"]:not([disabled])`);
    const label = button?.textContent?.trim();
    if (button?.getClientRects().length && label) items.push({ key, label: `${label}…`, onSelect: () => button.click() });
  }
  if (extra.newName && text.trim()) {
    const newName = extra.newName;
    items.push({ key: "new-name", label: "New person or thing…", icon: <UserAddOutlined />, onSelect: () => newName(text) });
  }
  add("note", "Extract to note", <FileTextOutlined />, ["Extract to note"]);
  add("task", "Turn into task", <CheckSquareOutlined />, ["Turn into task"]);
  if (items.length) items.push({ type: "divider" });
  items.push({ key: "copy", label: "Copy", icon: <CopyOutlined />, onSelect: () => copyText(message, text) });
  add("citation", "Copy citation", <CopyOutlined />, ["Copy citation"]);
  return items;
}
