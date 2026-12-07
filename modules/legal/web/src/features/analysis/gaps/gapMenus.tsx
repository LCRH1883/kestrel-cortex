import { CheckSquareOutlined, FileTextOutlined, NodeIndexOutlined, PartitionOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { claimUrl, taskUrl } from "@caseorg/ui/links/urls";
import { copyItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import type { GapRow } from "../insights/types";
import { appPath } from "../keyEvents/ui";
import { impactTargetOf } from "./api";

export type GapTab = "gap" | "impact" | "origins";

/** The menu of a gap row: the right panel's tabs for that gap, then the places the row links to. */
export function useGapMenu(code: string, show: (r: GapRow, tab: GapTab) => void) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  return (r: GapRow): ContextMenuItem[] => {
    const target = r.target.href ? appPath(r.target.href) : null;
    const tasked = r.task && r.task.status !== "not_pursued";
    return tidy([
      r.task
        ? { key: "gap", label: "Show gap and task", icon: <FileTextOutlined />, onSelect: () => show(r, "gap") }
        : {
            key: "gap",
            label: "Create task, defer or record as not pursued…",
            icon: <CheckSquareOutlined />,
            onSelect: () => show(r, "gap"),
          },
      !!impactTargetOf(r.target) && {
        key: "impact",
        label: "Review impact",
        icon: <PartitionOutlined />,
        onSelect: () => show(r, "impact"),
      },
      r.type === "provenance" && {
        key: "origins",
        label: "Source origins",
        icon: <NodeIndexOutlined />,
        onSelect: () => show(r, "origins"),
      },
      { type: "divider" },
      !!target && {
        key: "target",
        label: `Open ${r.target.local_id ?? "what it is about"}`,
        icon: <FileTextOutlined />,
        onSelect: () => navigate(target),
      },
      !!target && newTabItem(kit, target),
      !!r.claim && {
        key: "claim",
        label: `Open allegation ${r.claim}`,
        icon: <FileTextOutlined />,
        onSelect: () => navigate(claimUrl(code, r.claim!)),
      },
      !!tasked && {
        key: "task",
        label: "Open the task",
        icon: <CheckSquareOutlined />,
        onSelect: () => navigate(taskUrl(code, r.task!.id)),
      },
      { type: "divider" },
      copyItem(kit, "copy-text", "Copy gap text", `${r.type_label}: ${r.message} (${r.target.label})`),
    ]);
  };
}
