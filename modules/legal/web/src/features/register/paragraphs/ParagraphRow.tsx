import { EllipsisOutlined, EnterOutlined, PushpinFilled, ScissorOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Button, Checkbox, Input, InputNumber, Tooltip } from "antd";
import { Fragment, useEffect, useRef, useState, type HTMLAttributes, type KeyboardEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import type { RegisterParagraphRow } from "../types";
import { answerChip, answerNote } from "./answers";
import { MarkedPieces } from "./MarkedText";
import {
  allegationWords, amendedWord, caretOffsetAt, codePoints, pageText, paragraphView, printedDiffers, selectionWithin, sentenceBreaks,
  type MarksView, type RemovedParagraph,
} from "./paragraphText";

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
  active: boolean;
  onActive: () => void;
  onOpen: () => void;
  editing: RowEditing;
  gap?: [number, number];
  backToMain: boolean;
  actions: ParagraphRowActions;
  /** Context-menu binding from useContextMenuAt. */
  menuProps: HTMLAttributes<HTMLElement>;
  /** Strike-outs and underlines shown, or the wording as it now stands, or as it stood before the amendment. */
  view: MarksView;
  /** Open the row's menu from its ⋯ button. */
  onMore: (button: HTMLElement) => void;
  /** Menu binding for a paragraph struck out whole that is printed after this one. */
  removedMenu: (removed: RemovedParagraph) => HTMLAttributes<HTMLElement>;
}

/**
 * One paragraph of the list: its box and number, its wording indented by level, then its answers and claims.
 * The text can be split where the user right-clicks, or in split mode (click a point, press Enter).
 */
export function ParagraphRow({
  code, p, checked, active, onActive, onOpen, editing, gap, backToMain, actions, menuProps, view, onMore, removedMenu,
}: Props) {
  const textRef = useRef<HTMLDivElement>(null);
  const isHeading = p.kind === "heading";
  const usable = !!allegationWords(p);
  const shown = paragraphView(p.text, p.marks, view);
  const amended = isHeading ? "" : amendedWord(p);
  /** A place in the drawn wording (a DOM offset) as a place in the paragraph's text. */
  const textOffset = (domOffset: number) => {
    const drawn = shown.pieces.map((x) => x.text).join("");
    return shown.at[Math.min(codePoints(drawn, domOffset), shown.at.length - 1)];
  };
  const levelClass = `para-level-${Math.min(p.level, 2)}`;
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
    } else if (e.key === " " && usable) {
      e.preventDefault();
      actions.toggle();
    } else if (e.key === "Delete") {
      e.preventDefault();
      actions.remove();
    }
  }

  const notes = editing === "page" || p.left_out || p.page_manual || (!isHeading && printedDiffers(p)) || (p.page && !p.page_verified);

  return (
    <>
    <div
      className={`para-row ${levelClass}${active ? " is-active" : ""}${isHeading ? " is-heading" : ""}${p.left_out ? " is-left-out" : ""}`}
      tabIndex={0}
      aria-label={isHeading ? `Heading: ${p.text.slice(0, 60)}` : `Paragraph ${p.label}`}
      aria-current={active || undefined}
      {...menuProps}
      onKeyDown={onRowKey}
      onFocus={(e) => e.target === e.currentTarget && onActive()}
      onClick={(e) => {
        // A button, link, box or editor in the row keeps its own click; so does wording being selected.
        if ((e.target as HTMLElement).closest("button, a, label, input, textarea") || window.getSelection()?.toString()) return;
        onOpen();
      }}
    >
      <div className="para-no">
        {isHeading ? <span className="sr-only">Heading</span> : editing === "label" ? (
          <LabelEditor p={p} onSave={actions.setLabel} onCancel={() => actions.setEditing(null)} />
        ) : (
          <Checkbox disabled={!usable} checked={checked} onChange={actions.toggle}>
            <span className="reg-para-num" aria-label={`Paragraph ${p.label}`} title="Double-click to type a label"
              onDoubleClick={(e) => {
                e.preventDefault();
                actions.setEditing("label");
              }}>
              <span className="reg-para-sym" aria-hidden>¶</span>
              {view === "shown" && p.marks?.old_label && (
                <del className="para-removed reg-para-old" title="The number struck out in the PDF">{p.marks.old_label}</del>
              )}
              {view === "before" ? (shown.empty ? "" : p.marks?.old_label || p.label) // a paragraph the amendment added had no number
                : view === "shown" && p.marks?.label_added
                  ? <ins className="para-added" title="The number is underlined in the PDF: added or changed">{p.label}</ins>
                  : p.label}
            </span>
            {p.label_pinned && (
              <Tooltip title="Label typed by hand: kept when renumbering">
                <PushpinFilled className="reg-para-pin" aria-label="Label set by hand" />
              </Tooltip>
            )}
          </Checkbox>
        )}
      </div>
      <div className="para-body">
      {backToMain && (
        <div className="reg-para-back" aria-label="Back to main paragraph numbering">
          <EnterOutlined aria-hidden /> main numbering
        </div>
      )}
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
            className={isHeading ? "para-heading" : "para-serif"}
            onContextMenuCapture={(e) => {
              const el = textRef.current;
              if (!el) return;
              const sel = selectionWithin(el);
              const caret = caretOffsetAt(el, e.clientX, e.clientY);
              actions.noteCaret({
                offset: caret == null ? null : textOffset(caret),
                selection: sel ? [textOffset(sel[0]), textOffset(sel[1])] : null,
              });
            }}
          >
            {shown.empty && !isHeading ? (
              <span className="para-none">
                {view === "before" ? "Added by the amendment." : view === "now" ? "Struck out by the amendment." : ""}
              </span>
            ) : <MarkedPieces pieces={shown.pieces} />}
          </div>
        )
      )}
      {p.corrected_text && <div className="reg-para-corrected">Correction: {p.corrected_text}</div>}
      {notes && (
        <div className="para-notes">
          {p.left_out && <span title="Kept here, but not searched, counted or compared. Right-click to put it back.">Left out</span>}
          {!isHeading && printedDiffers(p) && <span title="The number printed in the PDF">printed ¶ {p.source_label}</span>}
          {editing === "page" ? (
            <PageEditor p={p} onSave={actions.setPage} onCancel={() => actions.setEditing(null)} />
          ) : p.page ? (
            <Button size="small" type="link" className="para-page" aria-label={`Show PDF page ${p.page}`} onClick={() => actions.showPage(p.page!)}>
              {pageText(p)}
            </Button>
          ) : null}
          {p.page_manual && <span>page set by hand</span>}
          {p.page && !p.page_manual && !p.page_verified && (
            <span title="The text could not be found in the PDF text, so this page is unchecked">page unchecked</span>
          )}
        </div>
      )}
      </div>
      {!isHeading && (
        <div className="para-answers">
          {amended && <span className="para-amended" title="What the amendment did to this paragraph">{amended}</span>}
          {/* No answer is the usual state and the "No answer" tab counts it, so only an answer gets a label. */}
          {!p.responses.length && p.level === 0 && !p.left_out && p.standing.some((s) => s.state === "answered") && (
            <StatusChip>Answered in its sub-paragraphs</StatusChip>
          )}
          {p.responses.map((r) => {
            const chip = answerChip(r);
            const note = answerNote(r);
            return (
              <Fragment key={r.id}>
                <StatusChip tone={chip.tone}
                  title={[r.responding_party, r.stance_label, r.basis_kind_label, r.rule_reference, r.summary].filter(Boolean).join(" · ")}>
                  {p.responses.length > 1 && `${r.responding_party}: `}{chip.label}
                </StatusChip>
                {note && <span className="para-answer-note">{note}</span>}
              </Fragment>
            );
          })}
          {p.claims.length > 0 && (
            <span className="para-claims">
              {p.claims.map((c) => (
                <RefLink key={c.id} to={claimUrl(code, c.local_id)} title={`${c.title} (${c.role_label})`}>
                  <span className="mono">{c.local_id}</span>
                </RefLink>
              ))}
            </span>
          )}
        </div>
      )}
      <Button className="para-more" size="small" type="text" icon={<EllipsisOutlined />}
        aria-label={isHeading ? "More actions for this heading" : `More actions for paragraph ${p.label}`}
        onClick={(e) => onMore(e.currentTarget)} />
    </div>
    {view !== "now" && shown.removed.map((r) => (
      <div key={r.range[0]} className={`para-row para-struck-row${view === "before" ? " is-before" : ""}`} {...removedMenu(r)}
        aria-label={`Paragraph ${r.label}, struck out`}
        title="Struck out whole by the amendment. It is kept with the paragraph above, and no answer is expected.">
        <div className="para-no">
          <span className="reg-para-num">
            <span className="reg-para-sym" aria-hidden>¶</span>
            {view === "before" ? r.label : <del className="para-removed">{r.label}</del>}
          </span>
        </div>
        <div className="para-body">
          <div className="para-serif">{view === "before" ? r.text : <del className="para-removed">{r.text}</del>}</div>
        </div>
        <div className="para-answers"><span className="para-amended">Struck out</span></div>
      </div>
    ))}
    </>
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
