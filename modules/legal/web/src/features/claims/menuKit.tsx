import { CopyOutlined, ExportOutlined, LinkOutlined } from "@caseorg/ui/icons";
import { App as AntApp } from "antd";
import { useMemo, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyText } from "@caseorg/ui/menus/copy";
import { OPEN_NEW } from "@caseorg/core-web/features/settings/newWindow";

/** What a context menu needs on the claims and analysis screens: copy, new tab, and the same confirmations. */
export function useMenuKit() {
  const { message, modal } = AntApp.useApp();
  return useMemo(
    () => ({
      message,
      copy: (text: string, what = "Text") => copyText(message, text, what),
      newTab: (path: string) => window.open(absolute(path), "_blank", "noopener"),
      /** The confirmation the screen's own Popconfirm asks, as a dialog (the menu has no anchor to pop from). */
      confirm: (o: { title: string; content?: ReactNode; okText: string; onOk: () => unknown }) =>
        modal.confirm({ title: o.title, content: o.content, okText: o.okText, okButtonProps: { danger: true }, onOk: o.onOk }),
    }),
    [message, modal],
  );
}

export type MenuKit = ReturnType<typeof useMenuKit>;

/** An in-app path as a full link (for "Copy link"). */
export const absolute = (path: string) => new URL(path, window.location.origin).href;

/** "Open in new tab" for an in-app path. */
export const newTabItem = (kit: MenuKit, path: string, key = "open-tab"): ContextMenuItem => ({
  key,
  label: OPEN_NEW,
  icon: <ExportOutlined />,
  onSelect: () => kit.newTab(path),
});

/** "Copy …" for a piece of text. */
export const copyItem = (kit: MenuKit, key: string, label: string, text: string): ContextMenuItem => ({
  key,
  label,
  icon: <CopyOutlined />,
  onSelect: () => kit.copy(text),
});

/** "Copy link" for an in-app path. */
export const copyLinkItem = (kit: MenuKit, path: string, label = "Copy link"): ContextMenuItem => ({
  key: "copy-link",
  label,
  icon: <LinkOutlined />,
  onSelect: () => kit.copy(absolute(path)),
});

/** Drops leading, trailing and doubled dividers (left behind by items that do not apply). */
export function tidy(items: (ContextMenuItem | false | null | undefined)[]): ContextMenuItem[] {
  const out: ContextMenuItem[] = [];
  for (const i of items) {
    if (!i) continue;
    const divider = "type" in i;
    if (divider && (out.length === 0 || "type" in out[out.length - 1])) continue;
    out.push(i);
  }
  while (out.length && "type" in out[out.length - 1]) out.pop();
  return out;
}

type Bound = {
  onContextMenu: (e: MouseEvent<HTMLElement>) => void;
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => void;
};

/**
 * A row's own handlers plus the menu's: keeps the row's key handling (Enter, arrows) and adds the menu keys.
 * `inner` stops a handled menu event from reaching an outer row that has a menu of its own.
 */
export function withMenu<T extends { onKeyDown?: (e: KeyboardEvent<never>) => void }>(
  row: T,
  menu: Bound,
  inner = false,
): T & Bound {
  return {
    ...row,
    onContextMenu: (e: MouseEvent<HTMLElement>) => {
      menu.onContextMenu(e);
      if (inner && e.defaultPrevented) e.stopPropagation();
    },
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      menu.onKeyDown(e);
      if (e.defaultPrevented) {
        if (inner) e.stopPropagation();
        return;
      }
      row.onKeyDown?.(e as KeyboardEvent<never>);
    },
  };
}
