import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  EditOutlined,
  EllipsisOutlined,
  EyeInvisibleOutlined,
  EyeOutlined,
  FileSearchOutlined,
  FontSizeOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MergeCellsOutlined,
  NumberOutlined,
  ScissorOutlined,
  StrikethroughOutlined,
} from "@caseorg/ui/icons";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { tidy } from "../../claims/menuKit";
import type { RegisterParagraphRow } from "../types";

export interface ParagraphEditActions {
  splitAt: (offsets: number[]) => void;
  openSplit: () => void;
  merge: (withWhich: "previous" | "next") => void;
  indent: (delta: 1 | -1) => void;
  move: (direction: "up" | "down") => void;
  editLabel: () => void;
  autoLabel: () => void;
  editPage: () => void;
  resetPage: () => void;
  setKind: (kind: "paragraph" | "heading") => void;
  changePart: () => void;
  remove: () => void;
  /** Strike out the selected text by hand, or take a strike-out off it. */
  strike: (range: [number, number], struck: boolean) => void;
  /** Back to what the PDF prints struck out and underlined. */
  resetMarks: () => void;
  /** Keep the row but take it out of the pleading's content, or put it back. */
  leaveOut: (leftOut: boolean) => void;
}

/** A selection that covers at least one character. */
export const picked = (sel: [number, number] | null | undefined): sel is [number, number] => !!sel && sel[1] > sel[0];

/** What can be done with words selected in a paragraph: strike them out (or take that off), or cut them out as a paragraph. */
export function selectionItems(sel: [number, number], a: ParagraphEditActions, struck: [number, number][] = []): ContextMenuItem[] {
  const covered = struck.reduce((n, [s, e]) => n + Math.max(0, Math.min(e, sel[1]) - Math.max(s, sel[0])), 0);
  return tidy([
    covered < sel[1] - sel[0] && { key: "strike", label: "Strike out", icon: <StrikethroughOutlined />, onSelect: () => a.strike(sel, true) },
    covered > 0 && { key: "unstrike", label: "Remove the strike-out", icon: <StrikethroughOutlined />, onSelect: () => a.strike(sel, false) },
    { key: "split-selection", label: "Make this its own paragraph", icon: <ScissorOutlined />, onSelect: () => a.splitAt([sel[0], sel[1]]) },
  ]);
}

/** The menu for a paragraph struck out whole that the PDF prints after another one. */
export function removedItems(range: [number, number], a: ParagraphEditActions): ContextMenuItem[] {
  return [
    {
      key: "unstrike",
      label: "Remove the strike-out (it joins the paragraph above)",
      icon: <StrikethroughOutlined />,
      onSelect: () => a.strike(range, false),
    },
  ];
}

/**
 * Structure corrections for one paragraph. `main` are the ones done often (split, join, leave out);
 * `more` holds the rest (order, level, number, page, Part); `remove` deletes it.
 * `at` is where in the wording the right-click landed, when it landed in the wording.
 */
export function paragraphEditParts(
  p: RegisterParagraphRow,
  pos: { first: boolean; last: boolean; canIndent: boolean },
  a: ParagraphEditActions,
  at: number | null = null,
): { main: ContextMenuItem[]; more: ContextMenuItem[]; remove: ContextMenuItem } {
  const heading = p.kind === "heading";
  const leftOut: ContextMenuItem = p.left_out
    ? { key: "left-out", label: "Put back in the pleading", icon: <EyeOutlined />, onSelect: () => a.leaveOut(false) }
    : { key: "left-out", label: "Leave out of the pleading", icon: <EyeInvisibleOutlined />, onSelect: () => a.leaveOut(true) };
  const kind: ContextMenuItem = heading
    ? { key: "kind", label: "Make this a paragraph", icon: <FontSizeOutlined />, onSelect: () => a.setKind("paragraph") }
    : { key: "kind", label: "Make this a heading (no number)", icon: <FontSizeOutlined />, onSelect: () => a.setKind("heading") };
  const main = tidy([
    !heading && at != null && at > 0 && at < p.text.length && {
      key: "split-here", label: "Split here", icon: <ScissorOutlined />, onSelect: () => a.splitAt([at]),
    },
    !heading && { key: "split", label: "Split…  (Enter)", icon: <ScissorOutlined />, onSelect: a.openSplit },
    !heading && !pos.first && {
      key: "merge-prev", label: "Join with the paragraph above", icon: <MergeCellsOutlined />, onSelect: () => a.merge("previous"),
    },
    heading && kind,
    leftOut,
  ]);
  const more = tidy([
    !heading && !pos.last && { key: "merge-next", label: "Join with the paragraph below", icon: <MergeCellsOutlined />, onSelect: () => a.merge("next") },
    !pos.first && { key: "up", label: "Move up  (Alt+↑)", icon: <ArrowUpOutlined />, onSelect: () => a.move("up") },
    !pos.last && { key: "down", label: "Move down  (Alt+↓)", icon: <ArrowDownOutlined />, onSelect: () => a.move("down") },
    !heading && {
      key: "indent",
      label: p.level === 0 ? "Make a sub-paragraph  (Alt+→)" : "Indent one level  (Alt+→)",
      icon: <MenuUnfoldOutlined />,
      disabled: !pos.canIndent,
      reason: pos.canIndent ? undefined : "Only one level below the paragraph above",
      onSelect: () => a.indent(1),
    },
    !heading && p.level > 0 && {
      key: "outdent",
      label: p.level === 1 ? "Back to a main paragraph  (Alt+←)" : "Outdent one level  (Alt+←)",
      icon: <MenuFoldOutlined />,
      onSelect: () => a.indent(-1),
    },
    { type: "divider", key: "d-label" },
    !heading && { key: "label", label: "Change the number…", icon: <NumberOutlined />, onSelect: a.editLabel },
    !heading && p.label_pinned && { key: "auto", label: "Number automatically", icon: <NumberOutlined />, onSelect: a.autoLabel },
    { key: "page", label: "Correct the page…", icon: <FileSearchOutlined />, onSelect: a.editPage },
    p.page_manual && { key: "page-auto", label: "Reset to the PDF page", icon: <FileSearchOutlined />, onSelect: a.resetPage },
    !heading && kind,
    { key: "part", label: "Move to another Part…", icon: <EditOutlined />, onSelect: a.changePart },
    p.marks?.manual && { key: "marks-auto", label: "Reset strike-outs to the PDF", icon: <StrikethroughOutlined />, onSelect: a.resetMarks },
  ]);
  return {
    main,
    more,
    remove: { key: "delete", label: heading ? "Delete heading  (Del)" : "Delete paragraph  (Del)", icon: <DeleteOutlined />, danger: true, onSelect: a.remove },
  };
}

/** The "More" sub-menu: the less-used actions, one level down and no deeper. */
export const moreItem = (children: ContextMenuItem[]): ContextMenuItem[] =>
  children.some((c) => !("type" in c)) ? [{ key: "more", label: "More", icon: <EllipsisOutlined />, children }] : [];
