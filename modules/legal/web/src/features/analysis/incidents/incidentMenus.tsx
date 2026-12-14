import { DeleteOutlined, EditOutlined, FileTextOutlined, FieldTimeOutlined, NodeIndexOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit, type MenuKit } from "../../claims/menuKit";
import { analysisHref } from "../selection";
import type { IncidentSummary } from "./api";

const incidentPath = (code: string, localId: string) => `/c/${code}/analysis/incidents/${encodeURIComponent(localId)}`;

/** The menu of an incident in the left list: open it (here, timeline, map), then copy. */
export function useIncidentMenu(code: string, onSelect: (localId: string) => void) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  return (inc: IncidentSummary): ContextMenuItem[] => {
    const path = incidentPath(code, inc.local_id);
    const tl = analysisHref(code, "timeline", { incident: inc.local_id });
    return tidy([
      { key: "open", label: `Open ${inc.local_id}`, icon: <FileTextOutlined />, onSelect: () => onSelect(inc.local_id) },
      newTabItem(kit, path),
      {
        key: "timeline",
        label: "Open in timeline",
        icon: <FieldTimeOutlined />,
        onSelect: () => navigate(`${tl}${tl.includes("?") ? "&" : "?"}lens=incident`),
      },
      {
        key: "map",
        label: "Open on map",
        icon: <NodeIndexOutlined />,
        onSelect: () => navigate(analysisHref(code, "map", { incidentNode: `incident:${inc.id}` })),
      },
      { type: "divider" },
      copyLinkItem(kit, path),
      copyItem(kit, "copy-id", `Copy ${inc.local_id}`, inc.local_id),
      copyItem(kit, "copy-label", "Copy name", `${inc.local_id} · ${inc.label}`),
    ]);
  };
}

/** The menu of an event in an incident: the row's own Actions, plus show and copy. */
export function memberRowItems(
  kit: MenuKit,
  o: {
    label: string;
    text: string;
    actions: { key: string; label: string }[];
    onSelect: () => void;
    onAction: (key: string) => void;
    onRemove: () => unknown;
  },
): ContextMenuItem[] {
  return tidy([
    { key: "show", label: "Show event details", icon: <FileTextOutlined />, onSelect: o.onSelect },
    { type: "divider" },
    ...o.actions
      .filter((a) => a.key !== "remove")
      .map((a) => ({ key: a.key, label: `${a.label}…`, icon: <EditOutlined />, onSelect: () => o.onAction(a.key) })),
    { type: "divider" },
    copyItem(kit, "copy-text", "Copy event", o.text),
    { type: "divider" },
    {
      key: "remove",
      label: "Remove from incident…",
      icon: <DeleteOutlined />,
      danger: true,
      onSelect: () =>
        kit.confirm({
          title: "Remove this event from the incident?",
          content: "The event itself and its accounts are kept.",
          okText: "Remove",
          onOk: o.onRemove,
        }),
    },
  ]);
}

export { useMenuKit };
