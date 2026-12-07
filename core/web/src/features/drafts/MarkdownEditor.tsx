import { markdown } from "@codemirror/lang-markdown";
import { BookOutlined } from "@ant-design/icons";
import { EditorState, Prec } from "@codemirror/state";
import { keymap } from "@codemirror/view";
import { Button, Tooltip } from "antd";
import { EditorView, basicSetup } from "codemirror";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { CitePicker } from "./cite/CitePicker";
import { citationMarkdown, type CiteFormatted } from "./cite/citeApi";

export interface MarkdownEditorHandle {
  /** Replace the whole text (load latest, restore, reopen a revision). */
  setText: (text: string) => void;
  focus: () => void;
  /** Put the cursor at the start of a 1-based line and scroll it to the top. */
  revealLine: (line: number) => void;
}

interface Props {
  initial: string;
  onChange: (text: string) => void;
  label: string;
  readOnly?: boolean;
}

/** CodeMirror 6 Markdown source editor. Uncontrolled: the parent keeps the text in a ref. */
export const MarkdownEditor = forwardRef<MarkdownEditorHandle, Props>(function MarkdownEditor(
  { initial, onChange, label, readOnly = false },
  ref,
) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const changeRef = useRef(onChange);
  changeRef.current = onChange;
  // The proceeding comes from the route (/c/:code/drafts/:draftId); the parent need not pass it.
  const { code } = useParams<{ code: string }>();
  const [citeOpen, setCiteOpen] = useState(false);

  useEffect(() => {
    if (!host.current) return;
    const v = new EditorView({
      doc: initial,
      parent: host.current,
      extensions: [
        Prec.highest(
          keymap.of([
            {
              key: "Mod-Shift-c",
              run: () => {
                if (readOnly) return false;
                setCiteOpen(true);
                return true;
              },
            },
          ]),
        ),
        basicSetup,
        markdown(),
        EditorView.lineWrapping,
        EditorState.readOnly.of(readOnly),
        EditorView.editable.of(!readOnly),
        EditorView.contentAttributes.of({ "aria-label": label }),
        EditorView.updateListener.of((u) => {
          if (u.docChanged) changeRef.current(u.state.doc.toString());
        }),
        EditorView.theme({
          "&": { height: "100%", fontSize: "14px" },
          ".cm-scroller": { fontFamily: "ui-monospace, SFMono-Regular, Menlo, 'Noto Sans Mono CJK KR', monospace", lineHeight: "1.6" },
          ".cm-content": { padding: "12px 0" },
          "&.cm-focused": { outline: "none" },
        }),
      ],
    });
    view.current = v;
    return () => {
      v.destroy();
      view.current = null;
    };
    // The editor is created once per mount; the parent remounts it per draft.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useImperativeHandle(ref, () => ({
    setText(text: string) {
      const v = view.current;
      if (!v) return;
      v.dispatch({ changes: { from: 0, to: v.state.doc.length, insert: text } });
    },
    focus() {
      view.current?.focus();
    },
    revealLine(n: number) {
      const v = view.current;
      if (!v) return;
      const line = v.state.doc.line(Math.max(1, Math.min(n, v.state.doc.lines)));
      v.dispatch({ selection: { anchor: line.from }, effects: EditorView.scrollIntoView(line.from, { y: "start", yMargin: 12 }) });
      v.focus();
    },
  }));

  /** Insert `[citation](url)` at the cursor (replacing any selection) and put the cursor after it. */
  function insertCitation(c: CiteFormatted) {
    const v = view.current;
    if (!v) return;
    const text = citationMarkdown(c);
    const { from, to } = v.state.selection.main;
    v.dispatch({
      changes: { from, to, insert: text },
      selection: { anchor: from + text.length },
      scrollIntoView: true,
    });
    focusSoon();
  }

  /** Focus after the picker's focus lock lets go (it is still mounted during this event). */
  function focusSoon() {
    requestAnimationFrame(() => view.current?.focus());
  }

  return (
    <div className="md-wrap">
      {!readOnly && code && (
        <div className="rn-toolbar" role="toolbar" aria-label="Markdown tools">
          <Tooltip title="Insert a citation to a saved case or legislation (Ctrl/⌘+Shift+C)">
            <Button size="small" type="text" icon={<BookOutlined />} onMouseDown={(e) => e.preventDefault()} onClick={() => setCiteOpen(true)} aria-label="Insert citation">
              Cite
            </Button>
          </Tooltip>
        </div>
      )}
      <div ref={host} className="draft-editor-cm" />
      {code && (
        <CitePicker
          code={code}
          open={citeOpen}
          onClose={() => {
            setCiteOpen(false);
            focusSoon();
          }}
          onInsert={insertCitation}
        />
      )}
    </div>
  );
});
