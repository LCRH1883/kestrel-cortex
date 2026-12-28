import { DownOutlined, EllipsisOutlined } from "../icons";
import { Button, Dropdown } from "antd";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { findMenuItem, toMenuItems, type ContextMenuItem } from "./ContextMenu";
import { focusWhenShown, openFocusForKey } from "./menuKeys";

/**
 * A toolbar's "⋯" menu: the screen's less frequent actions, after its one main button. The entries are the same
 * ContextMenuItem shape as right-click menus, so a disabled entry says why. `selectedKeys` ticks options that are
 * a current choice (a sort order or a layout).
 *
 * Keyboard: Enter, Space or ArrowDown open it on the first usable entry (ArrowUp on the last); the arrow keys move
 * between entries; Enter chooses one; Escape closes it and returns to the button. (antd's Dropdown alone leaves focus
 * on the button and ignores the arrow keys there.)
 */
export function MoreMenu({
  label,
  items,
  selectedKeys,
  className,
  children,
}: {
  /** The button's accessible name, e.g. "More actions for EM-12". */
  label: string;
  items: ContextMenuItem[];
  selectedKeys?: string[];
  className?: string;
  /** What the button shows instead of "⋯" (see PickMenu). */
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const popup = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const cancelFocus = useRef<() => void>(() => {});
  useEffect(() => () => cancelFocus.current(), []);

  const onKeyDown = (event: KeyboardEvent<HTMLElement>) => {
    // Keys pressed inside the open menu reach here through React's tree (the popup is the button's child there);
    // only a key on the button itself opens the menu.
    if (event.target !== event.currentTarget) return;
    if (open && event.key === "Escape") {
      // Opened with the mouse, focus is still on the button: Escape closes the menu, not the window around it.
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      return;
    }
    const which = openFocusForKey(event.key);
    if (!which) return;
    event.preventDefault(); // Enter/Space would also click the button and toggle the menu shut again
    setOpen(true);
    cancelFocus.current();
    cancelFocus.current = focusWhenShown(() => popup.current, which);
  };

  return (
    <Dropdown
      trigger={["click"]}
      open={open}
      onOpenChange={(next) => {
        if (!next) cancelFocus.current();
        setOpen(next);
      }}
      popupRender={(menu) => (
        <div ref={popup} onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          // Escape closes the menu and puts you back on the ⋯ button.
          event.stopPropagation();
          setOpen(false);
          button.current?.focus();
        }}>
          {menu}
        </div>
      )}
      menu={{
        items: toMenuItems(items),
        selectable: selectedKeys !== undefined,
        selectedKeys,
        onClick: ({ key, domEvent }) => {
          // Chosen with Enter: the key's default action would otherwise "press" whatever the chosen entry focuses
          // next (a dialog's first button), closing that dialog at once.
          if (domEvent.type === "keydown") domEvent.preventDefault();
          const item = findMenuItem(items, key);
          if (item && !("type" in item) && !item.disabled) {
            setOpen(false);
            item.onSelect?.();
          }
        },
      }}
    >
      {children ? (
        <button ref={button} type="button" className={`pick${className ? ` ${className}` : ""}`} aria-label={label}
          aria-haspopup="menu" aria-expanded={open} onKeyDown={onKeyDown}>
          {children}
          <DownOutlined className="pick-mark" />
        </button>
      ) : (
        <Button ref={button} size="small" type="text" className={className} icon={<EllipsisOutlined />} aria-label={label}
          aria-haspopup="menu" aria-expanded={open} onKeyDown={onKeyDown} />
      )}
    </Dropdown>
  );
}
