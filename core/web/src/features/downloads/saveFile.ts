import { friendlyMessage, isTransient, reportDown } from "@caseorg/api-client/connection.ts";
import { reportRefused } from "@caseorg/api-client/sessionSignals.ts";

/** What a page hears about a file: the desktop app says where it went, `saveFile` says why there is none. */
export type DownloadNews = { name: string; ok: boolean; why?: string };
export const DOWNLOAD_NEWS = "cortex-download";

const FAILED = "The download didn't finish. Try again.";
/** Making a long PDF takes a while; taking the frame away before the answer would stop it. */
const LONGEST_WAIT = 60 * 60_000;

/** Links `saveFile` clicked itself. */
const direct = new WeakSet<HTMLAnchorElement>();

/**
 * Save a file the server sends. Followed as a plain download link, an answer like "not allowed" is itself saved under
 * the file's name (WebKit on a Mac). In a hidden frame only a real file is saved, and the page can say what was wrong.
 * The name is the server's (Content-Disposition).
 */
export function saveFile(href: string): void {
  const frame = document.createElement("iframe");
  frame.hidden = true;
  frame.title = "File download";
  const giveUp = setTimeout(() => frame.remove(), LONGEST_WAIT);
  frame.addEventListener("load", () => {
    if (isEmpty(frame)) return; // the answer is a file, on its way to the disk
    clearTimeout(giveUp);
    frame.remove();
    void explain(href);
  });
  frame.src = href;
  document.body.append(frame);
}

function isEmpty(frame: HTMLIFrameElement): boolean {
  try {
    return frame.contentDocument?.URL === "about:blank";
  } catch {
    return false;
  }
}

/** The frame showed something instead of saving it, and a refusal cannot be read there. Ask again to learn why. */
async function explain(href: string): Promise<void> {
  const stop = new AbortController();
  try {
    const answer = await fetch(href, { credentials: "same-origin", signal: stop.signal });
    if (answer.ok) {
      stop.abort();
      followLink(href); // a file after all, one the browser would rather show
      return;
    }
    tell(await reason(answer));
  } catch {
    reportDown();
    tell(FAILED);
  }
}

export async function reason(answer: Response): Promise<string> {
  let data: Record<string, unknown> | undefined;
  try {
    data = await answer.json();
  } catch {
    /* not JSON: never shown */
  }
  if (isTransient(answer.status, data)) reportDown();
  if (answer.status === 401 || answer.status === 403) reportRefused();
  return `Not downloaded. ${friendlyMessage(answer.status, data, answer.statusText)}`;
}

function followLink(href: string): void {
  const link = document.createElement("a");
  link.href = href;
  link.download = "";
  direct.add(link);
  document.body.append(link);
  link.click();
  link.remove();
}

function tell(why: string): void {
  window.dispatchEvent(new CustomEvent<DownloadNews>(DOWNLOAD_NEWS, { detail: { name: "", ok: false, why } }));
}

type Click = Pick<MouseEvent, "defaultPrevented" | "button" | "metaKey" | "ctrlKey" | "shiftKey" | "altKey">;
type Link = Pick<HTMLAnchorElement, "href" | "origin"> & { hasAttribute: (name: string) => boolean };

/** Whether a plain click on this link downloads a file of this server's. A `blob:` link is already a checked file. */
export function savesFile(click: Click, link: Link, here: string): boolean {
  return !click.defaultPrevented && click.button === 0 && !click.metaKey && !click.ctrlKey && !click.shiftKey && !click.altKey
    && link.hasAttribute("download") && link.origin === here && /^https?:/.test(link.href);
}

/** Every `<a download>` in the page goes through `saveFile`. */
export function onLinkClick(event: MouseEvent): void {
  const link = event.target instanceof Element ? event.target.closest("a") : null;
  if (!link || direct.has(link) || !savesFile(event, link, location.origin)) return;
  event.preventDefault();
  saveFile(link.href);
}
