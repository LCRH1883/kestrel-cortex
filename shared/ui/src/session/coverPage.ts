/**
 * Puts one element over the whole page and makes everything else unreachable: not visible, not focusable, not read out,
 * and its keyboard shortcuts don't fire. The page behind is left exactly as it was. Returns the undo.
 */
export function coverPage(cover: HTMLElement): () => void {
  const hidden = new Set<HTMLElement>();
  const before = document.activeElement as HTMLElement | null;
  const hide = () => {
    for (const el of document.body.children) {
      // Dialogs and drawers sit beside the app in <body>, and one may still open: hide those too.
      if (el === cover || !(el instanceof HTMLElement) || hidden.has(el) || el.inert) continue;
      el.inert = true;
      hidden.add(el);
    }
  };
  // Shortcuts listen on the document and the window: keys typed here must not reach them.
  const stop = (e: Event) => e.stopPropagation();
  cover.addEventListener("keydown", stop);
  document.body.append(cover);
  document.body.classList.add("session-covered");
  hide();
  const watch = new MutationObserver(hide);
  watch.observe(document.body, { childList: true });
  (cover.querySelector<HTMLElement>("input[type=password]") ?? cover).focus();
  return () => {
    watch.disconnect();
    cover.removeEventListener("keydown", stop);
    cover.remove();
    hidden.forEach((el) => (el.inert = false));
    document.body.classList.remove("session-covered");
    before?.focus?.();
  };
}
