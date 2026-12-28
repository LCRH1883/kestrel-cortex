import { inAppWindow } from "./desktopBridge.ts";

/** Where a link that leaves this page opens. The desktop app has no tabs: there it is a window of its own. */
export const NEW_PLACE: "window" | "tab" = inAppWindow() ? "window" : "tab";

/** The menu item that opens something beside this page. */
export const OPEN_NEW = `Open in new ${NEW_PLACE}`;
/** The hint on a link that does. */
export const OPENS_NEW = `Open in a new ${NEW_PLACE}`;
