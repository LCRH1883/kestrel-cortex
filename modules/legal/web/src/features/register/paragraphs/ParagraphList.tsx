import { App as AntApp, AutoComplete, Checkbox, Modal } from "antd";
import { useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { CASE_DETAIL_FIELDS } from "../../case/details/caseDetailFromText";
import { useCaseDetailFromText } from "../../case/details/useCaseDetailFromText";
import { paragraphEdits, type ParagraphEditCall } from "../api";
import type { ParagraphEditResponse, PartNumberingStyle, RegisterParagraphRow } from "../types";
import { copyItem, tidy, useMenuKit } from "../../claims/menuKit";
import type { ParagraphMenuParts } from "../registerMenus";
import { moreItem, paragraphEditParts, picked, removedItems, selectionItems, type ParagraphEditActions } from "./paragraphEditMenu";
import { ParagraphRow, type RowEditing } from "./ParagraphRow";
import { allegationWords, visibleWords, amendedWord, numberingGaps, partRuns, returnsToMain, type MarksView } from "./paragraphText";
import { DEFAULT_STYLE, PartHeader } from "./PartHeader";

interface Props {
  code: string;
  /** Every paragraph: the structure edits need their true neighbours. */
  paragraphs: RegisterParagraphRow[];
  /** The ones to show. */
  visible: ReadonlySet<number>;
  activeId: number | null;
  /** The keyboard reached this paragraph. */
  onActive: (id: number) => void;
  /** This paragraph was clicked: show its details. */
  onOpen: (id: number) => void;
  styles: Record<string, PartNumberingStyle>;
  selectedIds: number[];
  setSelectedIds: (update: (prev: number[]) => number[]) => void;
  showPage: (page: number) => void;
  /** The worksheet's own items for a paragraph (answer, claims, copy). */
  baseMenu: (p: RegisterParagraphRow) => ParagraphMenuParts;
  /** Strike-outs and underlines shown, or the wording as it now stands, or as it stood before the amendment. */
  view: MarksView;
  send: (call: ParagraphEditCall, opts?: { preview?: boolean; done?: string }) => Promise<ParagraphEditResponse | null>;
}

type Caret = { offset: number | null; selection: [number, number] | null };

/**
 * The paragraph list, grouped by Part, with structure corrections: split at a point,
 * join, indent into sub-paragraphs and back, move, relabel, correct the page, headings, delete.
 */
export function ParagraphList({
  code, paragraphs, visible, activeId, onActive, onOpen, styles, selectedIds, setSelectedIds, showPage, baseMenu, send, view,
}: Props) {
  const { modal } = AntApp.useApp();
  const useAs = useCaseDetailFromText(code);
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();
  const [editing, setEditing] = useState<{ id: number; mode: RowEditing } | null>(null);
  const [partFor, setPartFor] = useState<RegisterParagraphRow | null>(null);
  const caret = useRef<{ id: number; caret: Caret } | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const gaps = useMemo(() => numberingGaps(paragraphs), [paragraphs]);
  const runs = useMemo(() => partRuns(paragraphs), [paragraphs]);
  const index = useMemo(() => new Map(paragraphs.map((p, i) => [p.id, i])), [paragraphs]);

  const toggle = (id: number) => setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  function focusRow(id: number) {
    requestAnimationFrame(() =>
      listRef.current?.querySelector<HTMLElement>(`[data-para-id="${id}"] > .para-row`)?.focus({ preventScroll: false }),
    );
  }

  /** Close an inline editor and put the keyboard back on its row. */
  function stopEditing(id: number) {
    setEditing(null);
    focusRow(id);
  }

  function canIndent(p: RegisterParagraphRow): boolean {
    const i = index.get(p.id) ?? 0;
    for (let j = i - 1; j >= 0; j--) {
      const q = paragraphs[j];
      if (q.part !== p.part) return false;
      if (q.kind === "paragraph") return p.level < Math.min(2, q.level + 1);
    }
    return false;
  }

  function actionsFor(p: RegisterParagraphRow): ParagraphEditActions {
    const i = index.get(p.id) ?? 0;
    const after = (res: ParagraphEditResponse | null, offset = 1) => res?.paragraphs[i + offset];
    return {
      splitAt: async (offsets) => {
        const res = await send(paragraphEdits.split(p.id, offsets));
        // Carry on splitting the remainder: the usual job is cutting one run-together paragraph into many.
        const next = after(res);
        if (!res) return;
        if (next && offsets.length === 1) setEditing({ id: next.id, mode: "split" });
        else stopEditing(p.id);
      },
      openSplit: () => setEditing({ id: p.id, mode: "split" }),
      merge: async (withWhich) => {
        const res = await send(paragraphEdits.merge(p.id, withWhich));
        const kept = withWhich === "previous" ? paragraphs[i - 1] : p;
        if (res) stopEditing(kept?.id ?? p.id);
      },
      indent: async (delta) => {
        if (await send(paragraphEdits.patch(p.id, { level_delta: delta }))) focusRow(p.id);
      },
      move: async (direction) => {
        if (await send(paragraphEdits.move(p.id, direction))) focusRow(p.id);
      },
      editLabel: () => setEditing({ id: p.id, mode: "label" }),
      autoLabel: () => void send(paragraphEdits.patch(p.id, { label: "" })),
      editPage: () => setEditing({ id: p.id, mode: "page" }),
      resetPage: () => void send(paragraphEdits.patch(p.id, { page: null }), { preview: false, done: "Page reset to the PDF page." }),
      setKind: (kind) => void send(paragraphEdits.patch(p.id, { kind })),
      changePart: () => setPartFor(p),
      strike: ([start, end], struck) =>
        void send(paragraphEdits.patch(p.id, { strike: { start, end, struck } }), {
          preview: false, done: struck ? "Struck out." : "Strike-out taken off.",
        }),
      resetMarks: () => void send(paragraphEdits.patch(p.id, { marks: null }), { preview: false, done: "Strike-outs reset to the PDF." }),
      leaveOut: (leftOut) =>
        void send(paragraphEdits.patch(p.id, { left_out: leftOut }), {
          preview: false, done: leftOut ? "Left out: kept here, but not searched or counted." : "Put back.",
        }),
      remove: () => {
        const above = paragraphs[i - 1] ?? paragraphs[i + 1];
        const target =
          [...paragraphs.slice(0, i)].reverse().find((q) => q.kind !== "heading") ??
          paragraphs.slice(i + 1).find((q) => q.kind !== "heading");
        const links = p.claims.length + p.responses.length;
        modal.confirm({
          title: p.kind === "heading" ? "Delete this heading?" : `Delete ¶ ${p.label}?`,
          content:
            links && target
              ? `${links === 1 ? "Its link" : `Its ${links} links`} to allegations and responses ${
                  links === 1 ? "moves" : "move"
                } to ¶ ${target.label}. The paragraphs after it are renumbered.`
              : "The paragraphs after it are renumbered. The PDF is not changed.",
          okText: "Delete",
          okButtonProps: { danger: true },
          onOk: async () => {
            await send(paragraphEdits.remove(p.id), { done: "Paragraph deleted." });
            if (above) focusRow(above.id);
          },
        });
      },
    };
  }

  /** The menu for words selected in a paragraph: about those words only. */
  function selectionMenu(p: RegisterParagraphRow, sel: [number, number], a: ParagraphEditActions): ContextMenuItem[] {
    const text = visibleWords(p, view, sel);
    return [
      ...selectionItems(sel, a, p.marks?.struck ?? []),
      {
        key: "use-as",
        label: "Use as",
        children: CASE_DETAIL_FIELDS.map((f) => ({ key: `use-${f.field}`, label: f.label, onSelect: () => void useAs(f.field, text) })),
      },
      { type: "divider", key: "d-copy" },
      copyItem(kit, "copy", "Copy", text),
    ];
  }

  /** Words selected: a short menu about the words. Otherwise the paragraph's menu, the less-used actions under More. */
  function menuFor(p: RegisterParagraphRow): ContextMenuItem[] {
    const i = index.get(p.id) ?? 0;
    const a = actionsFor(p);
    const here = caret.current?.id === p.id ? caret.current.caret : null;
    caret.current = null;
    if (p.kind === "paragraph" && picked(here?.selection)) return selectionMenu(p, here.selection, a);
    const edit = paragraphEditParts(p, { first: i === 0, last: i === paragraphs.length - 1, canIndent: canIndent(p) }, a, here?.offset ?? null);
    const base = p.kind === "paragraph" ? baseMenu(p) : { work: [], more: [], copy: [] };
    return tidy([
      ...base.work,
      { type: "divider", key: "d-edit" },
      ...edit.main,
      ...moreItem(tidy([...edit.more, { type: "divider", key: "d-show" }, ...base.more])),
      { type: "divider", key: "d-copy" },
      ...base.copy,
      { type: "divider", key: "d-delete" },
      edit.remove,
    ]);
  }

  return (
    <div ref={listRef}>
      {runs.map((run, runIdx) => {
        const rows = run.rows.filter((r) => visible.has(r.id));
        if (!rows.length) return null;
        const ids = rows.filter((r) => !!allegationWords(r)).map((r) => r.id);
        const allTicked = ids.length > 0 && ids.every((id) => selectedIds.includes(id));
        return (
          <div key={`${run.part}-${runIdx}`}>
            <PartHeader
              part={run.part}
              count={ids.length}
              amended={rows.filter((r) => r.kind === "paragraph" && amendedWord(r)).length}
              style={styles[run.part] ?? DEFAULT_STYLE}
              allTicked={allTicked}
              onTickAll={() =>
                setSelectedIds((prev) => (allTicked ? prev.filter((id) => !ids.includes(id)) : [...new Set([...prev, ...ids])]))
              }
              onStyle={(style) => void send(paragraphEdits.style(run.part, { ...style }))}
            />
            {rows.map((p) => {
              const a = actionsFor(p);
              const mode = editing?.id === p.id ? editing.mode : null;
              return (
                <div key={p.id} data-para-id={p.id}>
                  <ParagraphRow
                    code={code}
                    p={p}
                    active={p.id === activeId}
                    onActive={() => onActive(p.id)}
                    onOpen={() => onOpen(p.id)}
                    checked={selectedIds.includes(p.id)}
                    editing={mode}
                    gap={gaps.get(p.id)}
                    backToMain={returnsToMain(paragraphs, index.get(p.id) ?? 0)}
                    menuProps={rowMenu.bind(() => menuFor(p))}
                    view={view}
                    onMore={(button) => {
                      caret.current = null;
                      rowMenu.openAtButton(button, menuFor(p));
                    }}
                    removedMenu={(r) => rowMenu.bind(() => removedItems(r.range, a))}
                    actions={{
                      toggle: () => toggle(p.id),
                      showPage,
                      split: a.splitAt,
                      mergePrevious: () => a.merge("previous"),
                      setLabel: async (label) => {
                        stopEditing(p.id);
                        await send(paragraphEdits.patch(p.id, { label }));
                      },
                      setPage: async (page) => {
                        if (await send(paragraphEdits.patch(p.id, { page }), { preview: false, done: "Page corrected." })) {
                          stopEditing(p.id);
                        }
                      },
                      setEditing: (m) => (m ? setEditing({ id: p.id, mode: m }) : stopEditing(p.id)),
                      indent: a.indent,
                      move: a.move,
                      remove: a.remove,
                      noteCaret: (c) => {
                        caret.current = { id: p.id, caret: c };
                      },
                    }}
                  />
                </div>
              );
            })}
          </div>
        );
      })}
      {/* At body level: inside the tab pane a transformed ancestor would throw off its fixed position. */}
      {rowMenu.menu && createPortal(rowMenu.menu, document.body)}
      <ChangePartModal
        p={partFor}
        parts={[...new Set(paragraphs.map((q) => q.part))]}
        onClose={() => setPartFor(null)}
        onSave={async (part, following) => {
          if (partFor && (await send(paragraphEdits.patch(partFor.id, { part, following })))) setPartFor(null);
        }}
      />
    </div>
  );
}

function ChangePartModal({
  p,
  parts,
  onClose,
  onSave,
}: {
  p: RegisterParagraphRow | null;
  parts: string[];
  onClose: () => void;
  onSave: (part: string, following: boolean) => void;
}) {
  const [part, setPart] = useState("");
  const [following, setFollowing] = useState(true);
  return (
    <Modal
      open={!!p}
      title={p ? `Part for ${p.kind === "heading" ? "this heading" : `¶ ${p.label}`}` : ""}
      okText="Change Part"
      onCancel={onClose}
      onOk={() => onSave(part.trim(), following)}
      afterOpenChange={(o) => {
        if (o && p) {
          setPart(p.part);
          setFollowing(true);
        }
      }}
      destroyOnHidden
    >
      <div style={{ display: "grid", gap: 10 }}>
        <AutoComplete
          value={part}
          onChange={setPart}
          options={parts.map((x) => ({ value: x, label: x || "No part" }))}
          placeholder="Part 2: Relief sought"
          aria-label="Part"
        />
        <Checkbox checked={following} onChange={(e) => setFollowing(e.target.checked)}>
          Also the paragraphs after it in the same Part
        </Checkbox>
      </div>
    </Modal>
  );
}
