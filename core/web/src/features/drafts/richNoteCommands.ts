// The "/" commands of the rich note editor, and which of them a typed query finds.
import type { Editor } from "@tiptap/react";

export interface SlashItem {
  id: string;
  label: string;
  hint: string;
  keywords: string;
  run: (editor: Editor) => void;
}

interface SlashActions {
  insertReference: () => void;
  cite: () => void;
  linkBlock: (editor: Editor) => void;
  makeTask: (editor: Editor) => void;
}

export function noteSlashCommands({ insertReference, cite, linkBlock, makeTask }: SlashActions): SlashItem[] {
  return [
    {
      id: "h1",
      label: "Heading 1",
      hint: "Large section heading",
      keywords: "h1 heading title",
      run: (ed) => ed.chain().focus().toggleHeading({ level: 1 }).run(),
    },
    {
      id: "h2",
      label: "Heading 2",
      hint: "Subsection heading",
      keywords: "h2 heading subtitle",
      run: (ed) => ed.chain().focus().toggleHeading({ level: 2 }).run(),
    },
    {
      id: "h3",
      label: "Heading 3",
      hint: "Small heading",
      keywords: "h3 heading",
      run: (ed) => ed.chain().focus().toggleHeading({ level: 3 }).run(),
    },
    {
      id: "bullet",
      label: "Bullet List",
      hint: "Unordered bullet points",
      keywords: "bullet list ul",
      run: (ed) => ed.chain().focus().toggleBulletList().run(),
    },
    {
      id: "ordered",
      label: "Numbered List",
      hint: "Ordered list items",
      keywords: "numbered ordered list ol",
      run: (ed) => ed.chain().focus().toggleOrderedList().run(),
    },
    {
      id: "checklist",
      label: "Checklist (To-do)",
      hint: "Checkable action items",
      keywords: "todo checklist task checkbox",
      run: (ed) => ed.chain().focus().toggleTaskList().run(),
    },
    {
      id: "quote",
      label: "Quote block",
      hint: "Quoted passage or callout",
      keywords: "quote blockquote callout",
      run: (ed) => ed.chain().focus().toggleBlockquote().run(),
    },
    {
      id: "table",
      label: "Table (3×3)",
      hint: "Insert a 3×3 table with header",
      keywords: "table grid matrix",
      run: (ed) => ed.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run(),
    },
    {
      id: "divider",
      label: "Divider",
      hint: "Horizontal rule",
      keywords: "divider hr line rule",
      run: (ed) => ed.chain().focus().setHorizontalRule().run(),
    },
    {
      id: "ref",
      label: "Insert Reference ([[)",
      hint: "Clickable link to a Claim, Evidence, Correspondence, or Authority",
      keywords: "reference link cite claim evidence [[",
      run: () => insertReference(),
    },
    {
      id: "cite",
      label: "Cite (case or legislation)",
      hint: "Insert a McGill-style citation linked to the authority or section — Ctrl/⌘+Shift+C",
      keywords: "cite citation case authority legislation statute section pinpoint mcgill",
      run: () => cite(),
    },
    {
      id: "source-needed",
      label: "Source needed",
      hint: "Mark a place that still needs a source; it is listed under Sources",
      keywords: "source needed missing citation proof",
      run: (ed) => ed.chain().focus().insertContent({ type: "text", text: "[source needed]" }).run(),
    },
    {
      id: "block-link",
      label: "Link this block to Claim / Evidence",
      hint: "Create a backlink from this block to a case item",
      keywords: "backlink link block claim evidence",
      run: (ed) => linkBlock(ed),
    },
    {
      id: "task",
      label: "Turn this block into Task",
      hint: "Create a case task from the current paragraph",
      keywords: "task action followup todo create",
      run: (ed) => makeTask(ed),
    },
  ];
}

export function findSlashCommands(
  commands: SlashItem[], query: string, { blockLinks, savedNote }: { blockLinks: boolean; savedNote: boolean },
): SlashItem[] {
  const q = query.toLowerCase().trim();
  // A task needs a saved note to point back to.
  const offered = commands.filter((c) => (c.id !== "block-link" || blockLinks) && (c.id !== "task" || savedNote));
  if (!q) return offered;
  const hits = offered.filter(
    (c) => c.label.toLowerCase().includes(q) || c.keywords.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q),
  );
  // A command named by the query (e.g. "/cite") comes first, ahead of commands that only mention it.
  const named = (c: SlashItem) => c.id.startsWith(q) || c.label.toLowerCase().startsWith(q);
  return [...hits.filter(named), ...hits.filter((c) => !named(c))];
}
