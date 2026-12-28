// What the rich note editor reads out of its text: the Markdown, and where a link in it leads.
import type { Editor } from "@tiptap/react";
import type { MarkdownStorage } from "tiptap-markdown";

export function getMarkdown(editor: Editor): string {
  const storage = editor.storage as unknown as { markdown?: MarkdownStorage };
  return storage.markdown?.getMarkdown() ?? editor.getText();
}

export function resolveInternalRoute(href: string, code: string): string | null {
  if (href.startsWith("/c/")) return href;
  if (href.startsWith("caseorg://")) {
    const rest = href.slice("caseorg://".length);
    const [kind, ...parts] = rest.split("/");
    const tail = parts.join("/");
    if (kind === "claim" || kind === "claims") return `/c/${code}/claims/${tail}`;
    if (kind === "evidence" || kind === "read") return `/c/${code}/read/${tail}`;
    if (kind === "correspondence") return `/c/${code}/correspondence`;
    if (kind === "authority" || kind === "authorities") return `/c/${code}/authorities`;
    if (kind === "chronology") return `/c/${code}/chronology`;
    if (kind === "draft" || kind === "drafts") return `/c/${code}/drafts/${tail}`;
    return `/c/${code}/${rest}`;
  }
  return null;
}
