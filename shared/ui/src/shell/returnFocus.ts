/**
 * When a dialog closes, the keyboard goes back to the control it was opened from.
 *
 * Dialogs here are often removed the moment they close, or were opened from a menu that is gone by then, so the
 * browser would drop focus to the top of the page. This remembers the last few controls used outside a dialog and
 * returns to the most recent one that is still on the screen. It acts only when nothing else has taken focus.
 */
const DIALOG = ".ant-modal-root, .ant-drawer, [role=dialog]";
const REMEMBERED = 6;

function usable(el: HTMLElement): boolean {
  return el.isConnected && el.getClientRects().length > 0 && !el.closest("[inert]") && !(el as HTMLButtonElement).disabled;
}

export function installReturnFocus(doc: Document = document): () => void {
  const outside: HTMLElement[] = [];
  let inDialog = false;
  let timer: number | undefined;

  const back = (tries: number) => {
    timer = undefined;
    if (!inDialog || (doc.activeElement && doc.activeElement !== doc.body)) return;
    const open = [...doc.querySelectorAll<HTMLElement>(".ant-modal, .ant-drawer-section")].some((d) => d.getClientRects().length > 0);
    if (open) {
      // Another dialog is open, or this one is still closing: look again for up to a second.
      if (tries > 0) timer = window.setTimeout(() => back(tries - 1), 100);
      return;
    }
    inDialog = false;
    [...outside].reverse().find(usable)?.focus({ preventScroll: true });
  };
  const soon = () => {
    if (!inDialog) return;
    window.clearTimeout(timer);
    timer = window.setTimeout(() => back(10), 60);
  };
  const onFocusIn = (e: FocusEvent) => {
    const el = e.target;
    if (!(el instanceof HTMLElement)) return;
    inDialog = !!el.closest(DIALOG);
    if (inDialog) return;
    const at = outside.indexOf(el);
    if (at >= 0) outside.splice(at, 1);
    outside.push(el);
    if (outside.length > REMEMBERED) outside.shift();
  };
  const watch = new MutationObserver(soon); // a dialog's holder is a direct child of <body>

  doc.addEventListener("focusin", onFocusIn);
  doc.addEventListener("focusout", soon);
  watch.observe(doc.body, { childList: true });
  return () => {
    window.clearTimeout(timer);
    doc.removeEventListener("focusin", onFocusIn);
    doc.removeEventListener("focusout", soon);
    watch.disconnect();
  };
}
