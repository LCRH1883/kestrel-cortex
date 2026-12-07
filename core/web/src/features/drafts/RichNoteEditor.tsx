import {
  BoldOutlined,
  BookOutlined,
  CheckSquareOutlined,
  FilePdfOutlined,
  HighlightOutlined,
  ItalicOutlined,
  LinkOutlined,
  MinusOutlined,
  NodeIndexOutlined,
  OrderedListOutlined,
  PrinterOutlined,
  ScheduleOutlined,
  TableOutlined,
  UnderlineOutlined,
  UnorderedListOutlined,
} from "@ant-design/icons";
import Highlight from "@tiptap/extension-highlight";
import Link from "@tiptap/extension-link";
import Placeholder from "@tiptap/extension-placeholder";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import TaskItem from "@tiptap/extension-task-item";
import TaskList from "@tiptap/extension-task-list";
import Underline from "@tiptap/extension-underline";
import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { App, Button, Divider, Tooltip } from "antd";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Markdown, type MarkdownStorage } from "tiptap-markdown";
import { CitePicker } from "./cite/CitePicker";
import { citationNodes, type CiteFormatted } from "./cite/citeApi";
import { draftsApi } from "./draftsApi";
import type { MarkdownEditorHandle } from "./MarkdownEditor";
import { ReferencePickerModal, type PickedTarget } from "./ReferencePickerModal";

export interface RichNoteEditorHandle extends MarkdownEditorHandle {
  getCurrentBlockText: () => string;
}

interface Props {
  code: string;
  draftId: number;
  title: string;
  initial: string;
  onChange: (markdown: string) => void;
  onCreateBlockLink: (target: PickedTarget, excerpt: string) => Promise<void> | void;
  label: string;
  readOnly?: boolean;
}

interface SlashItem {
  id: string;
  label: string;
  hint: string;
  keywords: string;
  run: (editor: Editor) => void;
}

interface SlashState {
  from: number;
  to: number;
  query: string;
  top: number;
  left: number;
}

function getMarkdown(editor: Editor): string {
  const storage = editor.storage as unknown as { markdown?: MarkdownStorage };
  return storage.markdown?.getMarkdown() ?? editor.getText();
}

function resolveInternalRoute(href: string, code: string): string | null {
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

export const RichNoteEditor = forwardRef<RichNoteEditorHandle, Props>(function RichNoteEditor(
  { code, draftId, title, initial, onChange, onCreateBlockLink, label, readOnly = false },
  ref,
) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const wrapRef = useRef<HTMLDivElement>(null);
  const changeRef = useRef(onChange);
  changeRef.current = onChange;

  const lastMarkdownRef = useRef(initial);
  const suppressNextRef = useRef(false);

  const [slash, setSlash] = useState<SlashState | null>(null);
  const [slashIdx, setSlashIdx] = useState(0);
  const [pickerMode, setPickerMode] = useState<"reference" | "block-link" | null>(null);
  const [pickerExcerpt, setPickerExcerpt] = useState("");
  const [creatingTask, setCreatingTask] = useState(false);
  const [citeOpen, setCiteOpen] = useState(false);

  const slashRef = useRef<SlashState | null>(null);
  slashRef.current = slash;
  const slashIdxRef = useRef(0);
  slashIdxRef.current = slashIdx;

  const getBlockText = useCallback((ed: Editor | null): string => {
    if (!ed) return "";
    const { $from } = ed.state.selection;
    const text = $from.parent.textContent.trim();
    return text.slice(0, 300);
  }, []);

  const openBlockLinkModal = useCallback(
    (ed: Editor | null) => {
      setPickerExcerpt(getBlockText(ed));
      setPickerMode("block-link");
    },
    [getBlockText],
  );

  const turnBlockIntoTask = useCallback(
    async (ed: Editor | null) => {
      const raw = getBlockText(ed);
      const taskTitle = raw.replace(/^[-*+\s\[\]xX]+/, "").trim() || `Follow up on ${title}`;
      setCreatingTask(true);
      try {
        await draftsApi.createTask(code, { title: taskTitle.slice(0, 240), draft_id: draftId });
        message.success(`Task created: ${taskTitle.slice(0, 60)}`);
      } catch (err) {
        message.error(`Could not create task: ${err instanceof Error ? err.message : String(err)}`);
      } finally {
        setCreatingTask(false);
      }
    },
    [code, draftId, getBlockText, message, title],
  );

  const slashCommands = useMemo<SlashItem[]>(
    () => [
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
        run: () => setPickerMode("reference"),
      },
      {
        id: "cite",
        label: "Cite (case or legislation)",
        hint: "Insert a McGill-style citation linked to the authority or section — Ctrl/⌘+Shift+C",
        keywords: "cite citation case authority legislation statute section pinpoint mcgill",
        run: () => setCiteOpen(true),
      },
      {
        id: "block-link",
        label: "Link this block to Claim / Evidence",
        hint: "Create a backlink from this block to a case item",
        keywords: "backlink link block claim evidence",
        run: (ed) => openBlockLinkModal(ed),
      },
      {
        id: "task",
        label: "Turn this block into Task",
        hint: "Create a case task from the current paragraph",
        keywords: "task action followup todo create",
        run: (ed) => {
          void turnBlockIntoTask(ed);
        },
      },
    ],
    [openBlockLinkModal, turnBlockIntoTask],
  );

  const filteredSlash = useMemo(() => {
    if (!slash) return [];
    const q = slash.query.toLowerCase().trim();
    if (!q) return slashCommands;
    const hits = slashCommands.filter(
      (c) => c.label.toLowerCase().includes(q) || c.keywords.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q),
    );
    // A command named by the query (e.g. "/cite") comes first, ahead of commands that only mention it.
    const named = (c: SlashItem) => c.id.startsWith(q) || c.label.toLowerCase().startsWith(q);
    return [...hits.filter(named), ...hits.filter((c) => !named(c))];
  }, [slash, slashCommands]);

  const filteredSlashRef = useRef<SlashItem[]>([]);
  filteredSlashRef.current = filteredSlash;

  const runSlashItem = useCallback((ed: Editor, item: SlashItem) => {
    const current = slashRef.current;
    if (current) {
      ed.chain().focus().deleteRange({ from: current.from, to: current.to }).run();
    }
    setSlash(null);
    setSlashIdx(0);
    item.run(ed);
  }, []);

  const editor = useEditor(
    {
      extensions: [
        StarterKit.configure({
          link: false,
          underline: false,
        }),
        Underline,
        Highlight.configure({ multicolor: false }),
        TaskList,
        TaskItem.configure({ nested: true }),
        Table.configure({ resizable: false }),
        TableRow,
        TableHeader,
        TableCell,
        Link.configure({
          openOnClick: false,
          autolink: true,
          HTMLAttributes: { class: "rn-link" },
        }),
        Placeholder.configure({
          placeholder: "Start writing… Type / for commands, or [[ to insert a case reference.",
        }),
        Markdown.configure({
          html: true,
          tightLists: true,
          bulletListMarker: "-",
          transformPastedText: true,
          transformCopiedText: true,
        }),
      ],
      content: initial,
      editable: !readOnly,
      editorProps: {
        attributes: {
          class: "rn-prosemirror cm-content",
          "aria-label": label,
        },
        handleKeyDown: (_view, event) => {
          if ((event.metaKey || event.ctrlKey) && event.shiftKey && !event.altKey && event.key.toLowerCase() === "c") {
            event.preventDefault();
            setSlash(null);
            setCiteOpen(true);
            return true;
          }
          const currentSlash = slashRef.current;
          if (!currentSlash) return false;
          const items = filteredSlashRef.current;
          if (event.key === "Escape") {
            event.preventDefault();
            setSlash(null);
            return true;
          }
          if (event.key === "ArrowDown") {
            event.preventDefault();
            if (items.length > 0) setSlashIdx((i) => (i + 1) % items.length);
            return true;
          }
          if (event.key === "ArrowUp") {
            event.preventDefault();
            if (items.length > 0) setSlashIdx((i) => (i - 1 + items.length) % items.length);
            return true;
          }
          if (event.key === "Enter" && items.length > 0) {
            event.preventDefault();
            const chosen = items[slashIdxRef.current] ?? items[0];
            if (chosen && editorRef.current) {
              runSlashItem(editorRef.current, chosen);
            }
            return true;
          }
          return false;
        },
        handleClick: (_view, _pos, event) => {
          const target = event.target as HTMLElement | null;
          const anchor = target?.closest("a");
          if (!anchor) return false;
          const href = anchor.getAttribute("href") || "";
          const route = resolveInternalRoute(href, code);
          if (route) {
            event.preventDefault();
            navigate(route);
            return true;
          }
          return false;
        },
      },
      onUpdate: ({ editor: ed }) => {
        if (suppressNextRef.current) {
          suppressNextRef.current = false;
        } else {
          const md = getMarkdown(ed);
          if (md !== lastMarkdownRef.current) {
            lastMarkdownRef.current = md;
            changeRef.current(md);
          }
        }

        if (readOnly) return;
        const { state } = ed;
        const { from, empty } = state.selection;
        if (!empty) {
          setSlash(null);
          return;
        }
        const $from = state.selection.$from;
        const textBefore = $from.parent.textBetween(0, $from.parentOffset, "\ufffc", "\ufffc");

        // Trigger inline reference picker on `[[`
        if (textBefore.endsWith("[[")) {
          setSlash(null);
          ed.chain().focus().deleteRange({ from: from - 2, to: from }).run();
          setPickerMode("reference");
          return;
        }

        // Trigger `/` slash menu at start of line or after whitespace
        const slashMatch = /(?:^|\s)(\/([^\s/]*))$/.exec(textBefore);
        if (slashMatch) {
          const token = slashMatch[1];
          const query = slashMatch[2] ?? "";
          const tokenFrom = from - token.length;
          const coords = ed.view.coordsAtPos(from);
          const hostRect = wrapRef.current?.getBoundingClientRect();
          const top = hostRect ? coords.bottom - hostRect.top + 6 : coords.bottom + 6;
          const left = hostRect ? Math.max(8, Math.min(coords.left - hostRect.left, hostRect.width - 280)) : coords.left;
          setSlash({ from: tokenFrom, to: from, query, top, left });
          setSlashIdx(0);
        } else if (slashRef.current) {
          setSlash(null);
        }
      },
    },
    [code, readOnly],
  );

  const editorRef = useRef<Editor | null>(null);
  editorRef.current = editor;

  // Keep editable synced if readOnly changes
  useEffect(() => {
    if (editor && editor.isEditable !== !readOnly) {
      editor.setEditable(!readOnly);
    }
  }, [editor, readOnly]);

  // Close slash menu on outside click
  useEffect(() => {
    if (!slash) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target?.closest(".rn-slash-menu")) setSlash(null);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [slash]);

  useImperativeHandle(ref, () => ({
    setText(text: string) {
      const ed = editorRef.current;
      if (!ed) return;
      const changed = text !== lastMarkdownRef.current;
      lastMarkdownRef.current = text;
      suppressNextRef.current = true;
      ed.commands.setContent(text);
      if (changed) changeRef.current(text);
    },
    focus() {
      editorRef.current?.commands.focus();
    },
    revealLine(line: number) {
      const ed = editorRef.current;
      if (!ed) return;
      // Find the heading or block roughly corresponding to the 1-based line in the markdown text.
      const lines = lastMarkdownRef.current.split("\n");
      const targetLine = (lines[Math.max(0, line - 1)] ?? "").replace(/^#{1,6}\s+/, "").trim();
      if (targetLine) {
        let foundPos: number | null = null;
        ed.state.doc.descendants((node, pos) => {
          if (foundPos !== null) return false;
          if (node.isTextblock && node.textContent.trim() === targetLine) {
            foundPos = pos + 1;
            return false;
          }
          return true;
        });
        if (foundPos !== null) {
          ed.chain().focus().setTextSelection(foundPos).scrollIntoView().run();
          return;
        }
      }
      ed.commands.focus();
    },
    getCurrentBlockText() {
      return getBlockText(editorRef.current);
    },
  }));

  const handlePickerSelect = useCallback(
    (target: PickedTarget, excerpt: string) => {
      const ed = editorRef.current;
      if (pickerMode === "reference" && ed) {
        const safeHref = target.target_url.replace(/"/g, "&quot;");
        const safeLabel = target.target_label
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;");
        ed.chain()
          .focus()
          .insertContent(`<a href="${safeHref}" class="rn-link">${safeLabel}</a> `)
          .run();
      } else if (pickerMode === "block-link") {
        void onCreateBlockLink(target, excerpt);
      }
    },
    [onCreateBlockLink, pickerMode],
  );

  const insertCitation = useCallback((c: CiteFormatted) => {
    const ed = editorRef.current;
    if (!ed) return;
    // The citation is one link (italics kept inside), followed by a plain space. The link mark is
    // inclusive (autolink), so without that unmarked space the next typed word would join the link.
    ed.chain().focus().insertContent(citationNodes(c)).run();
  }, []);

  const exportUrl = draftsApi.exportPdfUrl(code, draftId);

  return (
    <div ref={wrapRef} className="rn-wrap">
      {!readOnly && editor && (
        <div className="rn-toolbar" role="toolbar" aria-label="Note formatting">
          <Tooltip title="Heading 1">
            <Button
              size="small"
              type={editor.isActive("heading", { level: 1 }) ? "primary" : "text"}
              onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}
              aria-label="Heading 1"
            >
              H1
            </Button>
          </Tooltip>
          <Tooltip title="Heading 2">
            <Button
              size="small"
              type={editor.isActive("heading", { level: 2 }) ? "primary" : "text"}
              onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}
              aria-label="Heading 2"
            >
              H2
            </Button>
          </Tooltip>
          <Tooltip title="Heading 3">
            <Button
              size="small"
              type={editor.isActive("heading", { level: 3 }) ? "primary" : "text"}
              onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}
              aria-label="Heading 3"
            >
              H3
            </Button>
          </Tooltip>

          <Divider orientation="vertical" style={{ marginInline: 2 }} />

          <Tooltip title="Bold">
            <Button
              size="small"
              type={editor.isActive("bold") ? "primary" : "text"}
              icon={<BoldOutlined />}
              onClick={() => editor.chain().focus().toggleBold().run()}
              aria-label="Bold"
            />
          </Tooltip>
          <Tooltip title="Italic">
            <Button
              size="small"
              type={editor.isActive("italic") ? "primary" : "text"}
              icon={<ItalicOutlined />}
              onClick={() => editor.chain().focus().toggleItalic().run()}
              aria-label="Italic"
            />
          </Tooltip>
          <Tooltip title="Underline">
            <Button
              size="small"
              type={editor.isActive("underline") ? "primary" : "text"}
              icon={<UnderlineOutlined />}
              onClick={() => editor.chain().focus().toggleUnderline().run()}
              aria-label="Underline"
            />
          </Tooltip>
          <Tooltip title="Highlight">
            <Button
              size="small"
              type={editor.isActive("highlight") ? "primary" : "text"}
              icon={<HighlightOutlined />}
              onClick={() => editor.chain().focus().toggleHighlight().run()}
              aria-label="Highlight"
            />
          </Tooltip>

          <Divider orientation="vertical" style={{ marginInline: 2 }} />

          <Tooltip title="Bullet list">
            <Button
              size="small"
              type={editor.isActive("bulletList") ? "primary" : "text"}
              icon={<UnorderedListOutlined />}
              onClick={() => editor.chain().focus().toggleBulletList().run()}
              aria-label="Bullet list"
            />
          </Tooltip>
          <Tooltip title="Numbered list">
            <Button
              size="small"
              type={editor.isActive("orderedList") ? "primary" : "text"}
              icon={<OrderedListOutlined />}
              onClick={() => editor.chain().focus().toggleOrderedList().run()}
              aria-label="Numbered list"
            />
          </Tooltip>
          <Tooltip title="Checklist">
            <Button
              size="small"
              type={editor.isActive("taskList") ? "primary" : "text"}
              icon={<CheckSquareOutlined />}
              onClick={() => editor.chain().focus().toggleTaskList().run()}
              aria-label="Checklist"
            />
          </Tooltip>
          <Tooltip title="Quote block">
            <Button
              size="small"
              type={editor.isActive("blockquote") ? "primary" : "text"}
              onClick={() => editor.chain().focus().toggleBlockquote().run()}
              aria-label="Quote block"
            >
              “”
            </Button>
          </Tooltip>
          <Tooltip title="Insert 3×3 table">
            <Button
              size="small"
              type={editor.isActive("table") ? "primary" : "text"}
              icon={<TableOutlined />}
              onClick={() => editor.chain().focus().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()}
              aria-label="Insert table"
            />
          </Tooltip>
          <Tooltip title="Divider">
            <Button
              size="small"
              type="text"
              icon={<MinusOutlined />}
              onClick={() => editor.chain().focus().setHorizontalRule().run()}
              aria-label="Divider"
            />
          </Tooltip>

          <Divider orientation="vertical" style={{ marginInline: 2 }} />

          <Tooltip title="Insert clickable case reference (or type [[)">
            <Button
              size="small"
              type="text"
              icon={<LinkOutlined />}
              onClick={() => setPickerMode("reference")}
              aria-label="Insert reference"
            >
              Ref
            </Button>
          </Tooltip>
          <Tooltip title="Insert a citation to a saved case or legislation (/cite, Ctrl/⌘+Shift+C)">
            <Button
              size="small"
              type="text"
              icon={<BookOutlined />}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => setCiteOpen(true)}
              aria-label="Insert citation"
            >
              Cite
            </Button>
          </Tooltip>
          <Tooltip title="Link current block to a Claim, Evidence, Correspondence, or Authority">
            <Button
              size="small"
              type="text"
              icon={<NodeIndexOutlined />}
              onClick={() => openBlockLinkModal(editor)}
              aria-label="Link block to case item"
            >
              Link block
            </Button>
          </Tooltip>
          <Tooltip title="Turn current block into a Task">
            <Button
              size="small"
              type="text"
              icon={<ScheduleOutlined />}
              loading={creatingTask}
              onClick={() => void turnBlockIntoTask(editor)}
              aria-label="Turn block into task"
            >
              Task
            </Button>
          </Tooltip>

          <div className="rn-toolbar-spacer" />

          <Tooltip title="Print note">
            <Button
              size="small"
              type="text"
              icon={<PrinterOutlined />}
              onClick={() => window.print()}
              aria-label="Print note"
            >
              Print
            </Button>
          </Tooltip>
          <Tooltip title="Save offline PDF">
            <Button
              size="small"
              type="text"
              icon={<FilePdfOutlined />}
              href={exportUrl}
              aria-label="Save PDF"
            >
              Save PDF
            </Button>
          </Tooltip>
        </div>
      )}

      <div className="rn-print-header" aria-hidden>
        <div className="rn-print-code">{code}</div>
        <h1 className="rn-print-title">{title}</h1>
      </div>

      <div className="rn-scroll">
        <EditorContent editor={editor} className="rn-editor-host" />
      </div>

      {slash && filteredSlash.length > 0 && editor && (
        <div
          className="rn-slash-menu"
          role="listbox"
          aria-label="Insert block"
          style={{ top: slash.top, left: slash.left }}
        >
          {filteredSlash.map((item, idx) => (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={idx === slashIdx}
              className={`rn-slash-item${idx === slashIdx ? " is-active" : ""}`}
              onMouseDown={(e) => {
                e.preventDefault();
                runSlashItem(editor, item);
              }}
              onMouseEnter={() => setSlashIdx(idx)}
            >
              <span className="rn-slash-label">{item.label}</span>
              <span className="rn-slash-hint">{item.hint}</span>
            </button>
          ))}
        </div>
      )}

      <ReferencePickerModal
        code={code}
        open={pickerMode !== null}
        mode={pickerMode ?? "reference"}
        initialExcerpt={pickerExcerpt}
        onClose={() => setPickerMode(null)}
        onSelect={handlePickerSelect}
      />
      <CitePicker
        code={code}
        open={citeOpen}
        onClose={() => {
          setCiteOpen(false);
          editorRef.current?.commands.focus();
        }}
        onInsert={insertCitation}
      />
    </div>
  );
});
