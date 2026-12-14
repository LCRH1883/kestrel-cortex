import { Dropdown, type MenuProps } from "antd";
import { useCallback, useEffect, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { findMenuItem, TEXT_FIELDS, toMenuItems, type ContextMenuItem } from "./ContextMenu";

type Opened = { x: number; y: number; items: ContextMenuItem[]; returnTo: HTMLElement | null };

/**
 * A context menu opened at a point, for places where wrapping each item is not possible
 * (antd Table rows, list rows, canvas nodes). Spread `bind(itemsFor)` on the row element
 * (or return it from Table `onRow`) and render `menu` once.
 *
 * Opens on right-click at the pointer, and on the ContextMenu key or Shift+F10 when anything
 * inside the row has focus (at the row's top-left). Escape closes it and returns focus.
 */
export function useContextMenuAt() {
  const [opened, setOpened] = useState<Opened | null>(null);

  const close = useCallback((refocus: boolean) => {
    setOpened((cur) => {
      if (refocus && cur?.returnTo) {
        const el = cur.returnTo;
        requestAnimationFrame(() => {
          // An item that opened an editor has already moved focus there; leave it alone.
          const now = document.activeElement as HTMLElement | null;
          if (now && now !== document.body && !now.closest(".ant-dropdown")) return;
          el.focus({ preventScroll: true });
        });
      }
      return null;
    });
  }, []);

  useEffect(() => {
    if (!opened) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close(true);
      }
    };
    // A scroll still settling just after opening (a row scrolled into view) must not close the menu.
    const openedAt = performance.now();
    const onScroll = () => performance.now() - openedAt > 250 && close(false);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [opened, close]);

  const bind = useCallback(
    (itemsFor: () => ContextMenuItem[]) => ({
      onContextMenu: (e: MouseEvent<HTMLElement>) => {
        // Let the browser menu through for text fields, so copy/paste still works there.
        const t = e.target as HTMLElement;
        if (t.closest(TEXT_FIELDS)) return;
        const items = itemsFor();
        if (!items.length) return;
        e.preventDefault();
        e.stopPropagation(); // a nested row's menu wins over its parent row's
        setOpened({ x: e.clientX, y: e.clientY, items, returnTo: document.activeElement as HTMLElement | null });
      },
      onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
        if (e.key !== "ContextMenu" && !(e.shiftKey && e.key === "F10")) return;
        const items = itemsFor();
        if (!items.length) return;
        e.preventDefault();
        e.stopPropagation();
        const r = e.currentTarget.getBoundingClientRect();
        setOpened({ x: r.left + 16, y: r.top + 8, items, returnTo: document.activeElement as HTMLElement | null });
      },
    }),
    [],
  );

  const menuProps: MenuProps | undefined = opened
    ? {
        items: toMenuItems(opened.items),
        onClick: ({ key, domEvent }) => {
          domEvent.stopPropagation();
          const item = findMenuItem(opened.items, key);
          close(true);
          if (item && !("type" in item) && !item.disabled) item.onSelect?.();
        },
      }
    : undefined;

  const menu: ReactNode = opened ? (
    <Dropdown open menu={menuProps} onOpenChange={(o) => !o && close(false)} destroyOnHidden>
      <span
        aria-hidden
        style={{ position: "fixed", left: opened.x, top: opened.y, width: 1, height: 1, pointerEvents: "none" }}
      />
    </Dropdown>
  ) : null;

  function openAtButton(button: HTMLElement, items: ContextMenuItem[]) {
    const rect = button.getBoundingClientRect();
    setOpened({ x: rect.left, y: rect.bottom, items, returnTo: button });
  }

  return { bind, openAtButton, menu, close: () => close(false) };
}
