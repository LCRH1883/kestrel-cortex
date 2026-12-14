/** The parts of antd's message API a copy item uses (App.useApp().message fits). */
type Notify = { success: (text: string) => unknown; error: (text: string) => unknown };

/**
 * Copy text for a context-menu "Copy …" item and confirm it ("Label copied"), or say why it failed.
 * Pass the app's message instance (App.useApp().message) so the toast follows the theme.
 */
export const copyText = (message: Notify, text: string, what = "Text") =>
  navigator.clipboard.writeText(text).then(
    () => void message.success(`${what} copied`),
    () => void message.error(`Could not copy the ${what.toLowerCase()}`),
  );

/** Absolute link for an in-app path, for "Copy link" items. */
export const absoluteUrl = (path: string) => window.location.origin + path;

/** "Open in new tab" for an in-app path or an outside URL. */
export const openInNewTab = (url: string) => void window.open(url, "_blank", "noopener");
