import { Dropdown, type MenuProps } from "antd";
import { useCallback, useEffect, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { focusWhenShown, openPopup } from "./menuKeys";
import { findMenuItem, TEXT_FIELDS, toMenuItems, type ContextMenuItem } from "./ContextMenu";

/** `byKey`: opened from the keyboard, so the keyboard goes into the menu and comes back when it closes. */
type Opened = { x: number; y: number; items: ContextMenuItem[]; returnTo: HTMLElement | null; byKey: boolean };
const POPUP = "cm-popup";

/**
 * A context menu opened at a point, for places where wrapping each item is not possible
 * (antd Table rows, list rows, canvas nodes). Spread `bind(itemsFor)` on the row element
 * (or return it from Table `onRow`) and render `menu` once.
 *
 * Opens on right-click at the pointer, and on the ContextMenu key or Shift+F10 when anything
 * inside the row has focus (at the row's top-left). Opened from the keyboard, its first item has focus.
 * Escape closes it and returns focus.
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
    // Nor must a long menu scrolling to the item the arrow keys reached.
    const onScroll = (e: Event) => {
      const inside = e.target instanceof Element && e.target.closest(`.${POPUP}`);
      if (!inside && performance.now() - openedAt > 250) close(opened.byKey);
    };
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [opened, close]);

  useEffect(() => (opened?.byKey ? focusWhenShown(() => openPopup(document, POPUP), "first") : undefined), [opened]);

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
        setOpened({ x: e.clientX, y: e.clientY, items, returnTo: document.activeElement as HTMLElement | null, byKey: false });
      },
      onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
        if (e.key !== "ContextMenu" && !(e.shiftKey && e.key === "F10")) return;
        const items = itemsFor();
        if (!items.length) return;
        e.preventDefault();
        e.stopPropagation();
        const r = e.currentTarget.getBoundingClientRect();
        setOpened({ x: r.left + 16, y: r.top + 8, items, returnTo: document.activeElement as HTMLElement | null, byKey: true });
      },
    }),
    [],
  );

  const menuProps: MenuProps | undefined = opened
    ? {
        items: toMenuItems(opened.items),
        onClick: ({ key, domEvent }) => {
          domEvent.stopPropagation();
          // The same Enter must not also type a line into the box an item puts the focus in.
          if ("key" in domEvent) domEvent.preventDefault();
          const item = findMenuItem(opened.items, key);
          close(true);
          if (item && !("type" in item) && !item.disabled) item.onSelect?.();
        },
      }
    : undefined;

  const menu: ReactNode = opened ? (
    // A long menu near the middle of the screen fits neither below nor above the pointer: slide it so all of it shows.
    <Dropdown open menu={menuProps} onOpenChange={(o) => !o && close(opened.byKey)} destroyOnHidden
      align={{ overflow: { adjustX: true, adjustY: true, shiftY: true } }} classNames={{ root: POPUP }}>
      <span
        aria-hidden
        style={{ position: "fixed", left: opened.x, top: opened.y, width: 1, height: 1, pointerEvents: "none" }}
      />
    </Dropdown>
  ) : null;

  function openAtButton(button: HTMLElement, items: ContextMenuItem[]) {
    const rect = button.getBoundingClientRect();
    setOpened({ x: rect.left, y: rect.bottom, items, returnTo: button, byKey: button.matches(":focus-visible") });
  }

  return { bind, openAtButton, menu, close: () => close(false) };
}
