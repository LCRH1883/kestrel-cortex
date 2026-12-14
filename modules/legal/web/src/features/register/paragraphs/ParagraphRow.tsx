import { EnterOutlined, PushpinFilled, ScissorOutlined, WarningOutlined } from "@ant-design/icons";
import { Button, Checkbox, Input, InputNumber, Tooltip } from "antd";
import { useEffect, useRef, useState, type HTMLAttributes, type KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import type { RegisterParagraphRow } from "../types";
import { caretOffsetAt, codePoints, pageText, printedDiffers, selectionWithin, sentenceBreaks } from "./paragraphText";

export type RowEditing = "split" | "label" | "page" | null;

export interface ParagraphRowActions {
  toggle: () => void;
  showPage: (page: number) => void;
  /** Split at code-point offsets in the paragraph text. */
  split: (offsets: number[]) => void;
  mergePrevious: () => void;
  setLabel: (label: string) => void;
  setPage: (page: number | null) => void;
  setEditing: (mode: RowEditing) => void;
  indent: (delta: 1 | -1) => void;
  move: (direction: "up" | "down") => void;
  remove: () => void;
  /** Remember where in the text a right-click landed, for "Split here" in the menu. */
  noteCaret: (caret: { offset: number | null; selection: [number, number] | null }) => void;
}

interface Props {
  code: string;
  p: RegisterParagraphRow;
  checked: boolean;
  editing: RowEditing;
  gap?: [number, number];
  backToMain: boolean;
  actions: ParagraphRowActions;
  /** Context-menu binding from useContextMenuAt. */
  menuProps: HTMLAttributes<HTMLElement>;
}

/**
 * One paragraph of the worksheet list: indented by level, with its label, PDF page, text and links.
 * The text can be split where the user right-clicks, or in split mode (click a point, press Enter).
 */
export function ParagraphRow({ code, p, checked, editing, gap, backToMain, actions, menuProps }: Props) {
  const textRef = useRef<HTMLDivElement>(null);
  const isHeading = p.kind === "heading";
  const levelClass = `reg-para-level-${Math.min(p.level, 2)}`;
  const breaks = gap || editing === "split" ? sentenceBreaks(p.text) : [];

  function onRowKey(e: KeyboardEvent<HTMLDivElement>) {
    menuProps.onKeyDown?.(e as never);
    if (e.defaultPrevented || e.target !== e.currentTarget) return;
    if (e.altKey && (e.key === "ArrowRight" || e.key === "ArrowLeft")) {
      e.preventDefault();
      actions.indent(e.key === "ArrowRight" ? 1 : -1);
    } else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      actions.move(e.key === "ArrowUp" ? "up" : "down");
    } else if (e.key === "Enter" && !isHeading) {
      e.preventDefault();
      actions.setEditing("split");
    } else if (e.key === " " && !isHeading) {
      e.preventDefault();
      actions.toggle();
    } else if (e.key === "Delete") {
      e.preventDefault();
      actions.remove();
    }
  }

  return (
    <div
      className={`reg-para-item ${levelClass}${checked ? " is-selected" : ""}${isHeading ? " is-heading" : ""}`}
      tabIndex={0}
      aria-label={isHeading ? `Heading: ${p.text.slice(0, 60)}` : `Paragraph ${p.label}`}
      {...menuProps}
      onKeyDown={onRowKey}
    >
      {backToMain && (
        <div className="reg-para-back" aria-label="Back to main paragraph numbering">
          <EnterOutlined aria-hidden /> main numbering
        </div>
      )}
      <div className="reg-para-head">
        {isHeading ? (
          <span className="reg-pill reg-pill-muted">Heading</span>
        ) : editing === "label" ? (
          <LabelEditor p={p} onSave={actions.setLabel} onCancel={() => actions.setEditing(null)} />
        ) : (
          <Checkbox checked={checked} onChange={actions.toggle}>
            <span
              className="reg-para-num"
              aria-label={`Paragraph ${p.label}`}
              onDoubleClick={(e) => {
                e.preventDefault();
                actions.setEditing("label");
              }}
              title="Double-click to type a label"
            >
              <span className="reg-para-sym" aria-hidden>
                ¶
              </span>
              {p.label}
            </span>
            {p.label_pinned && (
              <Tooltip title="Label typed by hand: kept when renumbering">
                <PushpinFilled className="reg-para-pin" aria-label="Label set by hand" />
              </Tooltip>
            )}
          </Checkbox>
        )}
        {!isHeading && printedDiffers(p) && (
          <span className="reg-para-printed" title="The number printed in the PDF">
            printed ¶ {p.source_label}
          </span>
        )}
        {editing === "page" ? (
          <PageEditor p={p} onSave={actions.setPage} onCancel={() => actions.setEditing(null)} />
        ) : p.page ? (
          <Button
            size="small"
            type="link"
            style={{ padding: 0, height: "auto" }}
            onClick={() => actions.showPage(p.page!)}
            aria-label={`Show PDF page ${p.page}`}
          >
            {pageText(p)}
          </Button>
        ) : null}
        {p.page_manual && <span className="reg-para-note">page set by hand</span>}
        {p.page && !p.page_manual && !p.page_verified && (
          <span className="reg-para-note" title="The text could not be found in the PDF text, so this page is unchecked">
            page unchecked
          </span>
        )}
        <div className="reg-badges">
          {p.claims.map((c) => (
            <RefLink key={c.id} to={claimUrl(code, c.local_id)} title={c.title}>
              <span className="mono">{c.local_id}</span> ({c.role_label})
            </RefLink>
          ))}
        </div>
      </div>
      {gap && (
        <div className="reg-para-gap" role="note">
          <WarningOutlined aria-hidden /> The PDF numbering jumps to ¶ {gap[1] + 1} next.{" "}
          {gap[0] === gap[1] ? `¶ ${gap[0]} may be` : `¶ ${gap[0]}–${gap[1]} may be`} inside this paragraph.
          {breaks.length > 0 && (
            <Button size="small" type="link" icon={<ScissorOutlined />} onClick={() => actions.split(breaks)}>
              Split at each sentence end ({breaks.length + 1} paragraphs)
            </Button>
          )}
          <Button size="small" type="link" icon={<ScissorOutlined />} onClick={() => actions.setEditing("split")}>
            Split by hand
          </Button>
        </div>
      )}
      {editing === "split" ? (
        <SplitEditor
          text={p.text}
          breaks={breaks}
          onSplit={actions.split}
          onMergePrevious={actions.mergePrevious}
          onCancel={() => actions.setEditing(null)}
        />
      ) : (
        p.text && (
          <div
            ref={textRef}
            className={isHeading ? "reg-para-heading-text" : "reg-para-text"}
            onContextMenuCapture={(e) => {
              const el = textRef.current;
              if (!el) return;
              const sel = selectionWithin(el);
              const caret = caretOffsetAt(el, e.clientX, e.clientY);
              actions.noteCaret({
                offset: caret == null ? null : codePoints(p.text, caret),
                selection: sel ? [codePoints(p.text, sel[0]), codePoints(p.text, sel[1])] : null,
              });
            }}
          >
            {p.text}
          </div>
        )
      )}
      {p.corrected_text && <div className="reg-para-corrected">Correction: {p.corrected_text}</div>}
      {p.responses.length > 0 && (
        <div style={{ marginTop: 6, display: "grid", gap: 3 }}>
          {p.responses.map((r) => (
            <div key={r.id} style={{ fontSize: 12 }}>
              <span className="reg-pill">
                {r.responding_party}: <strong>{r.stance_label}</strong> ({r.basis_kind_label}
                {r.rule_reference ? ` · ${r.rule_reference}` : ""})
              </span>
              {r.summary && <span className="muted"> — {r.summary}</span>}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function LabelEditor({ p, onSave, onCancel }: { p: RegisterParagraphRow; onSave: (v: string) => void; onCancel: () => void }) {
  const [value, setValue] = useState(p.label_pinned ? p.label : "");
  return (
    <Input
      size="small"
      autoFocus
      style={{ width: 150 }}
      value={value}
      placeholder={`Automatic (${p.label})`}
      aria-label="Paragraph label (leave empty to number automatically)"
      onChange={(e) => setValue(e.target.value)}
      onPressEnter={() => onSave(value.trim())}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") onCancel();
      }}
      onBlur={onCancel}
    />
  );
}

function PageEditor({ p, onSave, onCancel }: { p: RegisterParagraphRow; onSave: (v: number | null) => void; onCancel: () => void }) {
  const [value, setValue] = useState<number | null>(p.page);
  // Saving the page it already has would only mark it "set by hand", so treat that as Cancel.
  const save = () => (value === p.page ? onCancel() : onSave(value));
  return (
    <span style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
      <InputNumber
        size="small"
        autoFocus
        min={1}
        style={{ width: 80 }}
        value={value}
        aria-label="PDF page"
        onChange={(v) => setValue(v == null ? null : Number(v))}
        onKeyDown={(e) => {
          // Handled here: InputNumber reads Enter on its wrapper, which stopPropagation would hide.
          e.stopPropagation();
          if (e.key === "Enter") save();
          else if (e.key === "Escape") onCancel();
        }}
      />
      <Button size="small" type="primary" onClick={save}>
        Save
      </Button>
      <Button size="small" onClick={onCancel}>
        Cancel
      </Button>
    </span>
  );
}

/**
 * The text in a caret-only box: click where the new paragraph should start and press Enter.
 * Selecting a passage and pressing Enter makes the passage its own paragraph. Backspace at the very
 * start merges with the paragraph above. The text itself can't be changed here.
 */
function SplitEditor({
  text,
  breaks,
  onSplit,
  onMergePrevious,
  onCancel,
}: {
  text: string;
  breaks: number[];
  onSplit: (offsets: number[]) => void;
  onMergePrevious: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.setSelectionRange(0, 0);
  }, []);

  function splitAtCaret() {
    const el = ref.current;
    if (!el) return;
    const a = codePoints(text, el.selectionStart);
    const b = codePoints(text, el.selectionEnd);
    onSplit(a === b ? [a] : [a, b]);
  }

  return (
    <div className="reg-para-split">
      <textarea
        ref={ref}
        className="reg-para-split-text"
        value={text}
        onChange={() => undefined}
        spellCheck={false}
        aria-label="Paragraph text: put the cursor where the new paragraph starts, then press Enter"
        rows={Math.min(14, Math.max(3, Math.ceil(text.length / 70)))}
        onKeyDown={(e) => {
          e.stopPropagation();
          const el = e.currentTarget;
          if (e.key === "Enter") {
            e.preventDefault();
            splitAtCaret();
          } else if (e.key === "Escape") {
            e.preventDefault();
            onCancel();
          } else if (e.key === "Backspace" && el.selectionStart === 0 && el.selectionEnd === 0) {
            e.preventDefault();
            onMergePrevious();
          } else if (e.key.length === 1 && !e.metaKey && !e.ctrlKey) {
            e.preventDefault(); // caret only: the printed text is not edited here
          }
        }}
        onPaste={(e) => e.preventDefault()}
        onCut={(e) => e.preventDefault()}
        onDrop={(e) => e.preventDefault()}
      />
      <div className="reg-para-split-bar">
        <span className="muted">
          Click where the new paragraph starts and press <kbd>Enter</kbd>. Select a passage to make it its own paragraph.{" "}
          <kbd>Backspace</kbd> at the start joins it to the paragraph above.
        </span>
        <span style={{ display: "inline-flex", gap: 6 }}>
          <Button size="small" type="primary" icon={<ScissorOutlined />} onClick={splitAtCaret}>
            Split here
          </Button>
          {breaks.length > 0 && (
            <Button size="small" icon={<ScissorOutlined />} onClick={() => onSplit(breaks)}>
              At each sentence end ({breaks.length + 1})
            </Button>
          )}
          <Button size="small" onClick={onCancel}>
            Done
          </Button>
        </span>
      </div>
    </div>
  );
}
