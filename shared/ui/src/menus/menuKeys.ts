/**
 * Keyboard for a menu button (WAI-ARIA menu button pattern): Enter, Space or ArrowDown on the button open the menu
 * with its first item focused; ArrowUp opens it with the last one focused. Inside the open menu the menu itself
 * moves between items with the arrow keys, Escape closes it and returns to the button.
 */
export type OpenFocus = "first" | "last";

export function openFocusForKey(key: string): OpenFocus | null {
  if (key === "ArrowDown" || key === "Enter" || key === " ") return "first";
  if (key === "ArrowUp") return "last";
  return null;
}

/** The items a keyboard user can land on: menu items that are not disabled, in order. */
export function focusableItems(root: ParentNode): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>('[role="menuitem"]'))
    .filter((el) => el.getAttribute("aria-disabled") !== "true");
}

/** The menu opened last with this class: one that is just closing may still be in the page. */
export function openPopup(root: ParentNode, className: string): HTMLElement | null {
  const open = root.querySelectorAll<HTMLElement>(`.${className}:not(.ant-dropdown-hidden)`);
  return open[open.length - 1] ?? null;
}

/**
 * Focus the first or last usable item once the menu is in the page. The popup appears after the click that opened
 * it, so this retries for a short while; timers rather than animation frames, which a hidden tab doesn't run.
 * Returns a cancel function.
 */
export function focusWhenShown(find: () => ParentNode | null, which: OpenFocus, tries = 25, wait = 16): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let left = tries;
  const attempt = () => {
    const root = find();
    const items = root ? focusableItems(root) : [];
    const target = which === "first" ? items[0] : items[items.length - 1];
    if (target) {
      target.focus();
      return;
    }
    if (root && left < tries - 3) {
      // Every entry is disabled: focus the menu itself so Escape and the reasons still work.
      const menu = root.querySelector<HTMLElement>('[role="menu"]');
      if (menu) {
        menu.focus();
        return;
      }
    }
    if (--left > 0) timer = setTimeout(attempt, wait);
  };
  timer = setTimeout(attempt, 0);
  return () => clearTimeout(timer);
}
