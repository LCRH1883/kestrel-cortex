import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  EditOutlined,
  FileSearchOutlined,
  FontSizeOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MergeCellsOutlined,
  NumberOutlined,
  ScissorOutlined,
} from "@ant-design/icons";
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
}

/** Splitting items for a right-click on the paragraph text: at the click, or around the selected passage. */
export function splitItems(
  caret: { offset: number | null; selection: [number, number] | null } | null,
  textLength: number,
  a: ParagraphEditActions,
): ContextMenuItem[] {
  const out: ContextMenuItem[] = [];
  const sel = caret?.selection;
  if (sel && sel[1] > sel[0]) {
    out.push({
      key: "split-selection",
      label: "Make the selected text its own paragraph",
      icon: <ScissorOutlined />,
      onSelect: () => a.splitAt([sel[0], sel[1]]),
    });
  }
  const at = caret?.offset;
  if (at != null && at > 0 && at < textLength) {
    out.push({ key: "split-here", label: "Split paragraph here", icon: <ScissorOutlined />, onSelect: () => a.splitAt([at]) });
  }
  return out;
}

/** Structure corrections for one paragraph: split, merge, level, order, label, page, Part, delete. */
export function paragraphEditItems(
  p: RegisterParagraphRow,
  pos: { first: boolean; last: boolean; canIndent: boolean },
  a: ParagraphEditActions,
): ContextMenuItem[] {
  const heading = p.kind === "heading";
  const children = tidy([
    !heading && { key: "split", label: "Split…  (Enter)", icon: <ScissorOutlined />, onSelect: a.openSplit },
    !pos.first && { key: "merge-prev", label: "Join with the paragraph above", icon: <MergeCellsOutlined />, onSelect: () => a.merge("previous") },
    !pos.last && { key: "merge-next", label: "Join with the paragraph below", icon: <MergeCellsOutlined />, onSelect: () => a.merge("next") },
    { type: "divider", key: "d-level" },
    !heading && {
      key: "indent",
      label: p.level === 0 ? "Make a sub-paragraph  (Alt+→)" : "Indent one level  (Alt+→)",
      icon: <MenuUnfoldOutlined />,
      disabled: !pos.canIndent,
      reason: pos.canIndent ? undefined : "Only one level below the paragraph above",
      onSelect: () => a.indent(1),
    },
    !heading &&
      p.level > 0 && {
        key: "outdent",
        label: p.level === 1 ? "Back to a main paragraph  (Alt+←)" : "Outdent one level  (Alt+←)",
        icon: <MenuFoldOutlined />,
        onSelect: () => a.indent(-1),
      },
    !pos.first && { key: "up", label: "Move up  (Alt+↑)", icon: <ArrowUpOutlined />, onSelect: () => a.move("up") },
    !pos.last && { key: "down", label: "Move down  (Alt+↓)", icon: <ArrowDownOutlined />, onSelect: () => a.move("down") },
    { type: "divider", key: "d-label" },
    !heading && { key: "label", label: "Type a label…", icon: <NumberOutlined />, onSelect: a.editLabel },
    !heading && p.label_pinned && { key: "auto", label: "Number automatically", icon: <NumberOutlined />, onSelect: a.autoLabel },
    { key: "page", label: "Correct the page…", icon: <FileSearchOutlined />, onSelect: a.editPage },
    p.page_manual && { key: "page-auto", label: "Reset to the PDF page", icon: <FileSearchOutlined />, onSelect: a.resetPage },
    heading
      ? { key: "kind", label: "Treat as a paragraph", icon: <FontSizeOutlined />, onSelect: () => a.setKind("paragraph") }
      : { key: "kind", label: "Treat as a heading (no number)", icon: <FontSizeOutlined />, onSelect: () => a.setKind("heading") },
    { key: "part", label: "Change Part…", icon: <EditOutlined />, onSelect: a.changePart },
    { type: "divider", key: "d-delete" },
    {
      key: "delete",
      label: "Delete paragraph  (Del)",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: a.remove,
    },
  ]);
  return [{ key: "edit", label: "Edit paragraph", icon: <EditOutlined />, children }];
}
