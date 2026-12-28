import { CheckSquareOutlined, CopyOutlined, DeleteOutlined, ExportOutlined, EyeOutlined, LinkOutlined } from "@caseorg/ui/icons";
import type { App } from "antd";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { taskUrl } from "@caseorg/ui/links/urls";
import type { Task } from "./types";
import { copyText as sharedCopy } from "@caseorg/ui/menus/copy";
import { OPEN_NEW } from "../settings/newWindow";

type AppApi = ReturnType<typeof App.useApp>;

/**
 * The context menu of a task row: open, open its source, mark done / to do, copy, and Delete with
 * the same confirmation as the editor's Delete button.
 */
export function taskMenuItems(
  code: string,
  task: Task,
  a: {
    sourceUrl: string | null;
    onOpen: () => void;
    onToggleDone: () => void;
    onDelete: () => void;
    navigate: ReturnType<typeof useNavigate>;
    app: Pick<AppApi, "message" | "modal">;
  },
): ContextMenuItem[] {
  const url = taskUrl(code, task.id);
  const copy = (text: string, what: string) => sharedCopy(a.app.message, text, what);
  return [
    { key: "open", label: "Open", icon: <EyeOutlined />, onSelect: a.onOpen },
    { key: "tab", label: OPEN_NEW, icon: <ExportOutlined />, onSelect: () => window.open(url, "_blank", "noopener") },
    {
      key: "source",
      label: task.source_label ? `Open ${task.source_label}` : "Open source",
      icon: <LinkOutlined />,
      disabled: !a.sourceUrl,
      reason: task.source_label ? "This source cannot be located" : "This task has no linked source",
      onSelect: () => a.sourceUrl && a.navigate(a.sourceUrl),
    },
    { type: "divider" },
    {
      key: "done",
      label: task.status === "done" ? "Mark to do" : "Mark done",
      icon: <CheckSquareOutlined />,
      onSelect: a.onToggleDone,
    },
    { type: "divider" },
    { key: "title", label: "Copy title", icon: <CopyOutlined />, onSelect: () => copy(task.title, "Title") },
    { key: "link", label: "Copy link", icon: <LinkOutlined />, onSelect: () => copy(window.location.origin + url, "Link") },
    { type: "divider" },
    {
      key: "delete",
      label: "Delete…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        a.app.modal.confirm({
          title: "Delete this task?",
          content: task.title,
          okText: "Delete",
          okButtonProps: { danger: true },
          onOk: a.onDelete,
        }),
    },
  ];
}
