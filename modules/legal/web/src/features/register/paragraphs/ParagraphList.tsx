import { App as AntApp, AutoComplete, Checkbox, Modal } from "antd";
import { useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { paragraphEdits, type ParagraphEditCall } from "../api";
import type { ParagraphEditResponse, PartNumberingStyle, RegisterParagraphRow } from "../types";
import { paragraphEditItems, splitItems, type ParagraphEditActions } from "./paragraphEditMenu";
import { ParagraphRow, type RowEditing } from "./ParagraphRow";
import { numberingGaps, partRuns, returnsToMain } from "./paragraphText";
import { DEFAULT_STYLE, PartHeader } from "./PartHeader";

interface Props {
  code: string;
  paragraphs: RegisterParagraphRow[];
  styles: Record<string, PartNumberingStyle>;
  selectedIds: number[];
  setSelectedIds: (update: (prev: number[]) => number[]) => void;
  showPage: (page: number) => void;
  /** The worksheet's own items for a paragraph (tick, allegations, responses, copy). */
  baseMenu: (p: RegisterParagraphRow, ticked: boolean, toggle: () => void) => ContextMenuItem[];
  send: (call: ParagraphEditCall, opts?: { preview?: boolean; done?: string }) => Promise<ParagraphEditResponse | null>;
}

type Caret = { offset: number | null; selection: [number, number] | null };

/**
 * The worksheet's paragraph list, grouped by Part, with structure corrections: split at a point,
 * join, indent into sub-paragraphs and back, move, relabel, correct the page, headings, delete.
 */
export function ParagraphList({ code, paragraphs, styles, selectedIds, setSelectedIds, showPage, baseMenu, send }: Props) {
  const { modal } = AntApp.useApp();
  const rowMenu = useContextMenuAt();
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
      listRef.current?.querySelector<HTMLElement>(`[data-para-id="${id}"] > .reg-para-item`)?.focus({ preventScroll: false }),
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

  function menuFor(p: RegisterParagraphRow): ContextMenuItem[] {
    const i = index.get(p.id) ?? 0;
    const a = actionsFor(p);
    const here = caret.current?.id === p.id ? caret.current.caret : null;
    caret.current = null;
    const top = splitItems(here, p.text.length, a);
    const edits = paragraphEditItems(p, { first: i === 0, last: i === paragraphs.length - 1, canIndent: canIndent(p) }, a);
    const ticked = selectedIds.includes(p.id);
    return [
      ...top,
      ...edits,
      ...(p.kind === "paragraph" ? [{ type: "divider" as const, key: "d-edit" }, ...baseMenu(p, ticked, () => toggle(p.id))] : []),
    ];
  }

  return (
    <div ref={listRef}>
      {runs.map((run, runIdx) => {
        const ids = run.rows.filter((r) => r.kind === "paragraph").map((r) => r.id);
        const allTicked = ids.length > 0 && ids.every((id) => selectedIds.includes(id));
        return (
          <div key={`${run.part}-${runIdx}`}>
            <PartHeader
              part={run.part}
              count={ids.length}
              style={styles[run.part] ?? DEFAULT_STYLE}
              allTicked={allTicked}
              onTickAll={() =>
                setSelectedIds((prev) => (allTicked ? prev.filter((id) => !ids.includes(id)) : [...new Set([...prev, ...ids])]))
              }
              onStyle={(style) => void send(paragraphEdits.style(run.part, { ...style }))}
            />
            {run.rows.map((p) => {
              const a = actionsFor(p);
              const mode = editing?.id === p.id ? editing.mode : null;
              return (
                <div key={p.id} data-para-id={p.id}>
                  <ParagraphRow
                    code={code}
                    p={p}
                    checked={selectedIds.includes(p.id)}
                    editing={mode}
                    gap={gaps.get(p.id)}
                    backToMain={returnsToMain(paragraphs, index.get(p.id) ?? 0)}
                    menuProps={rowMenu.bind(() => menuFor(p))}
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
