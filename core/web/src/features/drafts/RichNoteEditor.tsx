import { EditorContent, useEditor, type Editor } from "@tiptap/react";
import { App } from "antd";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CitePicker } from "./cite/CitePicker";
import { citationNodes, type CiteFormatted } from "./cite/citeApi";
import { draftsApi } from "./draftsApi";
import type { MarkdownEditorHandle } from "./MarkdownEditor";
import { ReferencePickerModal, type PickedTarget } from "./ReferencePickerModal";
import { findSlashCommands, noteSlashCommands, type SlashItem } from "./richNoteCommands";
import { noteExtensions } from "./richNoteExtensions";
import { RichNoteSlashMenu, type SlashState } from "./RichNoteSlashMenu";
import { getMarkdown, resolveInternalRoute } from "./richNoteText";
import { RichNoteToolbar } from "./RichNoteToolbar";

export interface RichNoteEditorHandle extends MarkdownEditorHandle {
  getCurrentBlockText: () => string;
  /** Put a clickable reference where the cursor is. */
  insertLink: (label: string, url: string) => void;
}

interface Props {
  code: string;
  draftId: number;
  title: string;
  initial: string;
  onChange: (markdown: string) => void;
  /** Offer "Link block"; left out where the whole note is linked instead. */
  onCreateBlockLink?: (target: PickedTarget, excerpt: string) => Promise<void> | void;
  /** A reference to a case item was put in the text. */
  onReference?: (url: string) => void;
  /** Notes: only the everyday formatting buttons; everything else stays under "/". */
  compact?: boolean;
  /** Show the formatting buttons (default) or leave the text on its own. */
  toolbar?: boolean;
  label: string;
  readOnly?: boolean;
}

export const RichNoteEditor = forwardRef<RichNoteEditorHandle, Props>(function RichNoteEditor(
  { code, draftId, title, initial, onChange, onCreateBlockLink, onReference, compact, toolbar = true, label, readOnly = false },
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
    () => noteSlashCommands({
      insertReference: () => setPickerMode("reference"),
      cite: () => setCiteOpen(true),
      linkBlock: openBlockLinkModal,
      makeTask: (ed) => void turnBlockIntoTask(ed),
    }),
    [openBlockLinkModal, turnBlockIntoTask],
  );

  const filteredSlash = useMemo(() => {
    if (!slash) return [];
    return findSlashCommands(slashCommands, slash.query, { blockLinks: !!onCreateBlockLink, savedNote: !!draftId });
  }, [slash, slashCommands, onCreateBlockLink, draftId]);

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
      extensions: noteExtensions(),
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
            event.stopPropagation(); // closes the "/" list only, not the window the note is in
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

  const insertLink = (label: string, url: string) => {
    const text = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const ed = editorRef.current;
    if (!ed) return;
    const { $from } = ed.state.selection;
    const before = $from.parent.textBetween(0, $from.parentOffset, undefined, " ");
    const gap = before && !/[\s([]$/.test(before) ? " " : "";
    ed.chain().focus().insertContent(`${gap}<a href="${text(url)}" class="rn-link">${text(label)}</a> `).run();
  };

  useImperativeHandle(ref, () => ({
    insertLink,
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
      if (pickerMode === "reference") {
        insertLink(target.target_label, target.target_url);
        onReference?.(target.target_url);
      } else if (pickerMode === "block-link") {
        void onCreateBlockLink?.(target, excerpt);
      }
    },
    [onCreateBlockLink, onReference, pickerMode],
  );

  const insertCitation = useCallback((c: CiteFormatted) => {
    const ed = editorRef.current;
    if (!ed) return;
    // The citation is one link (italics kept inside), followed by a plain space. The link mark is
    // inclusive (autolink), so without that unmarked space the next typed word would join the link.
    ed.chain().focus().insertContent(citationNodes(c)).run();
  }, []);

  return (
    <div ref={wrapRef} className="rn-wrap">
      {!readOnly && toolbar && editor && (
        <RichNoteToolbar
          editor={editor}
          compact={compact}
          onReference={() => setPickerMode("reference")}
          onCite={() => setCiteOpen(true)}
          onLinkBlock={onCreateBlockLink ? () => openBlockLinkModal(editor) : undefined}
          onMakeTask={draftId ? () => void turnBlockIntoTask(editor) : undefined}
          creatingTask={creatingTask}
        />
      )}

      <div className="rn-print-header" aria-hidden>
        <div className="rn-print-code">{code}</div>
        <h1 className="rn-print-title">{title}</h1>
      </div>

      <div className="rn-scroll">
        <EditorContent editor={editor} className="rn-editor-host" />
      </div>

      {slash && filteredSlash.length > 0 && editor && (
        <RichNoteSlashMenu
          slash={slash}
          items={filteredSlash}
          activeIndex={slashIdx}
          onHover={setSlashIdx}
          onPick={(item) => runSlashItem(editor, item)}
        />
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
