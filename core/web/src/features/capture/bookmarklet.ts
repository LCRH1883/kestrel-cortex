/**
 * The "Send to Case Organizer" browser button (a bookmarklet), and how the capture screen reads what it sends.
 *
 * What it does, run on any page the user is reading (CanLII, a court site, …):
 *   1. reads ONLY `location.href`, `document.title` (≤ 300 chars) and the highlighted text (≤ 4000 chars);
 *   2. opens `<app origin>/capture#u=…&t=…&s=…` in a new tab (encodeURIComponent; a fragment, so the values
 *      are not sent to any server or written to a request log);
 *   3. if the browser blocked the new tab, goes to that address in the same tab instead.
 * It never reads the page's HTML, never calls fetch/XHR from the third-party page and saves nothing:
 * the user checks the fields and clicks Save on the capture screen (normal session + CSRF).
 *
 * Why not `window.open(url, "_blank", "noopener")`: with "noopener" the browser always returns null, so a
 * blocked tab can't be told apart from an opened one and the fallback would also navigate the page being
 * read. The button opens the tab normally and then cuts the link back (`opener = null`), which has the
 * same effect for the capture page.
 *
 * Example (unit-style): on https://www.canlii.org/en/ca/scc/doc/2014/2014scc71/2014scc71.html with
 * "[93] Finally, I would hold …" highlighted, it opens
 *   http://127.0.0.1:5173/capture#u=https%3A%2F%2Fwww.canlii.org%2F…&t=Bhasin%20v.%20Hrynew…&s=%5B93%5D%20Finally…
 * and `readCaptureFragment("#u=…&t=…&s=…")` gives back `{ url, title, selection }` unchanged.
 */

export const MAX_URL = 2000;
export const MAX_TITLE = 300;
export const MAX_SELECTION = 4000;

/** The readable source. `__ORIGIN__` is replaced by the app's origin as a JSON string. */
const SOURCE = `(function () {
  var app = __ORIGIN__ + "/capture";
  var title = String(document.title || "").slice(0, ${MAX_TITLE});
  var sel = String(window.getSelection ? window.getSelection() : "").slice(0, ${MAX_SELECTION});
  var target = app + "#u=" + encodeURIComponent(location.href) +
    "&t=" + encodeURIComponent(title) + "&s=" + encodeURIComponent(sel);
  var tab = window.open(target, "_blank");
  if (tab) { try { tab.opener = null; } catch (e) {} }
  else { location.href = target; }
})();`;

/** The bookmarklet's code, readable (shown in the copy box). */
export function bookmarkletSource(origin: string): string {
  return SOURCE.replace("__ORIGIN__", JSON.stringify(origin));
}

/** The `javascript:` address to drag to the bookmarks bar (whitespace squeezed, still readable). */
export function bookmarkletHref(origin: string): string {
  const code = bookmarkletSource(origin)
    .split("\n")
    .map((line) => line.trim())
    .join(" ");
  return `javascript:${encodeURI(code)}`;
}

export interface CapturedPage {
  url: string;
  title: string;
  selection: string;
}

/** Read `#u=…&t=…&s=…` (as the bookmarklet writes it). Null when there is no page address or title. */
export function readCaptureFragment(hash: string): CapturedPage | null {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  if (!raw) return null;
  const values: Record<string, string> = {};
  for (const part of raw.split("&")) {
    const eq = part.indexOf("=");
    if (eq < 1) continue;
    try {
      values[part.slice(0, eq)] = decodeURIComponent(part.slice(eq + 1));
    } catch {
      /* a malformed escape: ignore that value */
    }
  }
  const page = {
    url: (values.u ?? "").slice(0, MAX_URL),
    title: (values.t ?? "").slice(0, MAX_TITLE),
    selection: (values.s ?? "").slice(0, MAX_SELECTION),
  };
  return page.url || page.title ? page : null;
}
