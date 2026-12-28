// Citations on the clipboard twice: with a link for a draft or Word, and as plain words.
import type { CiteFormatted } from "@caseorg/core-web/features/drafts/cite/citeApi";
import { absoluteUrl } from "@caseorg/ui/menus/copy";
import { quotation } from "./decisionKeys";

type Notify = { success: (text: string) => unknown; error: (text: string) => unknown };
export interface Clip { html: string; text: string }

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

function link(c: CiteFormatted): string {
  const words = c.segments.map((s) => (s.italic ? `<i>${esc(s.text)}</i>` : esc(s.text))).join("");
  return `<a href="${esc(absoluteUrl(c.url))}">${words}</a>`;
}

export const citationClip = (c: CiteFormatted): Clip => ({ html: link(c), text: c.text });

export function quotationClip(words: string, c: CiteFormatted): Clip {
  const mark = "\u0000"; // stands for the citation while the words around it are escaped
  return {
    html: `<p>${esc(quotation(words, mark)).replace(/\n/g, "<br>").replace(mark, () => link(c))}</p>`,
    text: quotation(words, c.text),
  };
}

/**
 * Copy something the server is still wording. The clipboard is opened inside the click with promised contents,
 * because Safari refuses it once the click is over.
 */
export async function copyClip(message: Notify, clip: Promise<Clip>, done: string): Promise<boolean> {
  const as = (type: string, pick: (c: Clip) => string) => clip.then((c) => new Blob([pick(c)], { type }));
  try {
    if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
      const html = as("text/html", (c) => c.html), text = as("text/plain", (c) => c.text);
      html.catch(() => {}); // the refusal itself is reported below, once
      text.catch(() => {});
      await navigator.clipboard.write([new ClipboardItem({ "text/html": html, "text/plain": text })]);
    } else {
      await navigator.clipboard.writeText((await clip).text);
    }
  } catch {
    // Either the server refused (say why) or the browser did.
    const why = await clip.then(() => "Could not copy. The browser did not allow it.", (e: Error) => e.message);
    message.error(why);
    return false;
  }
  message.success(done);
  return true;
}
