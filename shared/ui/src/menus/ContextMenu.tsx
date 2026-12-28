import { EllipsisOutlined } from "@caseorg/ui/icons";
import { Dropdown, Tooltip, type MenuProps } from "antd";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import "./menus.css";

/** One entry of a context menu. A disabled entry says why in `reason` (tooltip and accessible name). */
export type ContextMenuItem =
  | {
      key: string;
      label: ReactNode;
      icon?: ReactNode;
      disabled?: boolean;
      reason?: string;
      danger?: boolean;
      onSelect?: () => void;
      /** A sub-menu ("Set status ▸"); the parent itself is not selectable. */
      children?: ContextMenuItem[];
    }
  | { type: "divider"; key?: string };

/** Where focus returns when the menu closes: the item's own control, never the "⋯" button. */
const FOCUSABLE =
  "a[href]:not(.cm-more), button:not(.cm-more):not([disabled]), [tabindex]:not(.cm-more):not([tabindex='-1']), " +
  "input:not([disabled]), select, textarea";

/** Elements that keep the browser's own menu (cut, copy, paste, spelling). Checkboxes and radios don't. */
export const TEXT_FIELDS =
  "textarea, [contenteditable='true'], input:not([type]), input[type='text'], input[type='search'], " +
  "input[type='email'], input[type='url'], input[type='tel'], input[type='number'], input[type='password']";

/** The selectable entry with this key, searching sub-menus too. */
export function findMenuItem(list: ContextMenuItem[], key: string): ContextMenuItem | undefined {
  for (const i of list) {
    if (isDivider(i)) continue;
    if (i.key === key) return i;
    const inner = i.children && findMenuItem(i.children, key);
    if (inner) return inner;
  }
  return undefined;
}

const isDivider = (i: ContextMenuItem): i is { type: "divider"; key?: string } => "type" in i;

/** antd menu items for a list of context-menu entries (shared by ContextMenu and useContextMenuAt). */
export function toMenuItems(list: ContextMenuItem[]): NonNullable<MenuProps["items"]> {
  return list.map((i, n) =>
    isDivider(i)
      ? { type: "divider" as const, key: i.key ?? `divider-${n}` }
      : {
          key: i.key,
          ...(i.children?.length ? { children: toMenuItems(i.children) } : {}),
          // The label names the action; the icon is decoration (screen readers would read "delete" first).
          icon: i.icon ? <span aria-hidden>{i.icon}</span> : undefined,
          danger: i.danger,
          disabled: i.disabled,
          title: i.disabled && i.reason ? i.reason : undefined,
          label:
            i.disabled && i.reason ? (
              <Tooltip title={i.reason} placement="right">
                <span className="cm-disabled" aria-label={`${typeof i.label === "string" ? i.label : ""} (${i.reason})`}>
                  {i.label}
                </span>
              </Tooltip>
            ) : (
              i.label
            ),
        },
  );
}

/**
 * Right-click menu for one item, with the same menu on a visible "⋯" button (touch and keyboard)
 * and on the ContextMenu key or Shift+F10 while the item has focus. Escape closes it and returns
 * focus to the item. `items` is called only when the menu opens.
 */
export function ContextMenu({
  items,
  label,
  children,
  className,
  more = "top",
}: {
  items: () => ContextMenuItem[];
  /** Accessible name of the "⋯" button, e.g. "Actions for message 12". */
  label: string;
  children: ReactNode;
  className?: string;
  /** Corner for the "⋯" button, so it never covers a label at the item's top right. */
  more?: "top" | "bottom";
}) {
  const [at, setAt] = useState<"pointer" | "button" | null>(null);
  // The "⋯" button is a Tab stop only while its item has focus (one stop per list, not per item).
  const [focused, setFocused] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  const close = useCallback((refocus: boolean) => {
    setAt(null);
    if (refocus) {
      const target = wrap.current?.querySelector<HTMLElement>(FOCUSABLE) ?? button.current;
      requestAnimationFrame(() => target?.focus({ preventScroll: true }));
    }
  }, []);

  // Escape closes, wherever focus is (the menu popup lives in a portal).
  useEffect(() => {
    if (!at) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close(true);
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [at, close]);

  const menu = (open: boolean): MenuProps => {
    const list = open ? items() : [];
    return {
      items: toMenuItems(list),
      onClick: ({ key, domEvent }) => {
        domEvent.stopPropagation();
        const item = findMenuItem(list, key);
        close(true);
        if (item && !isDivider(item) && !item.disabled) item.onSelect?.();
      },
    };
  };

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
      e.preventDefault();
      e.stopPropagation();
      setAt("button");
    }
  };

  return (
    <Dropdown
      trigger={["contextMenu"]}
      menu={menu(at === "pointer")}
      open={at === "pointer"}
      onOpenChange={(open) => (open ? setAt((cur) => cur ?? "pointer") : at === "pointer" && setAt(null))}
      destroyOnHidden
    >
      <div ref={wrap} className={`cm-target${more === "bottom" ? " cm-more-bottom" : ""}${at ? " is-open" : ""}${className ? ` ${className}` : ""}`} onKeyDown={onKeyDown}
        // Text fields keep the browser's menu (copy, paste); stopping here keeps the Dropdown from opening.
        onContextMenuCapture={(e) => (e.target as HTMLElement).closest(TEXT_FIELDS) && e.stopPropagation()}
        onFocus={() => setFocused(true)}
        onBlur={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setFocused(false)}
      >
        {children}
        <Dropdown
          trigger={["click"]}
          menu={menu(at === "button")}
          open={at === "button"}
          onOpenChange={(open) => setAt(open ? "button" : null)}
          placement="bottomRight"
          destroyOnHidden
        >
          <button
            ref={button}
            type="button"
            className="cm-more"
            aria-label={label}
            aria-haspopup="menu"
            aria-expanded={at === "button"}
            title={`${label} (right-click, or Shift+F10)`}
            tabIndex={focused ? 0 : -1}
            onClick={(e) => e.stopPropagation()}
          >
            <EllipsisOutlined aria-hidden />
          </button>
        </Dropdown>
      </div>
    </Dropdown>
  );
}
