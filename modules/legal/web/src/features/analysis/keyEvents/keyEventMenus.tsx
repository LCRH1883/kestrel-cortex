import { ApartmentOutlined, FieldTimeOutlined, FileTextOutlined, NodeIndexOutlined } from "@ant-design/icons";
import { useNavigate, useSearchParams } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import type { KeyEventRow } from "../insights/types";
import { analysisHref, sharedContext } from "../selection";

/** The menu of a key-events row: the same places the details panel links to, plus copy. */
export function useKeyEventMenu(code: string, onSelect: (id: number) => void) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const kit = useMenuKit();
  return (r: KeyEventRow): ContextMenuItem[] => {
    const { compare, mode } = sharedContext(params);
    const ctx = { compare, mode, event: r.event.id };
    const chron = chronologyEventUrl(code, r.event.id);
    const incident = r.incidents[0]?.local_id;
    return tidy([
      { key: "details", label: "Show details", icon: <FileTextOutlined />, onSelect: () => onSelect(r.event.id) },
      { type: "divider" },
      { key: "chronology", label: "Open in chronology", icon: <FileTextOutlined />, onSelect: () => navigate(chron) },
      newTabItem(kit, chron),
      { key: "map", label: "Open on the map", icon: <ApartmentOutlined />, onSelect: () => navigate(analysisHref(code, "map", ctx)) },
      {
        key: "timeline",
        label: "Open on the timeline",
        icon: <FieldTimeOutlined />,
        onSelect: () => navigate(analysisHref(code, "timeline", ctx)),
      },
      !!incident && {
        key: "incident",
        label: `Open in incident ${incident}`,
        icon: <NodeIndexOutlined />,
        onSelect: () => navigate(analysisHref(code, "incidents", { ...ctx, incident })),
      },
      { type: "divider" },
      copyItem(kit, "copy-text", "Copy date and description", `${r.event.date_label || "Date unknown"}: ${r.event.description}`),
      copyLinkItem(kit, chron, "Copy link to the event"),
    ]);
  };
}
