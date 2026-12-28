import { ApartmentOutlined, FilePdfOutlined, FileTextOutlined, NodeIndexOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { chronologyEventUrl } from "@caseorg/ui/links/urls";
import { sourceWhere, type SourceRef } from "@caseorg/core-web/features/chronology/types";
import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { copyItem, copyLinkItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import { analysisHref, type AnalysisContext } from "../selection";
import type { TimelineItem } from "./api";

/**
 * One context menu for timeline items (the lists under the line, the table and the line itself): the same
 * links as the Details panel ("Open in incident", "Open on map", "Open in chronology") and the account's source.
 */
export function useTimelineMenu(a: {
  code: string;
  ctx: AnalysisContext;
  byId: Map<string, TimelineItem>;
  onSelect: (id: string) => void;
  onOpenSource: (src: SourceRef, inCase: string) => void;
}) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();

  function itemsFor(it: TimelineItem): ContextMenuItem[] {
    if (it.event_id === null) return tidy([
      { key: "details", label: "Show details", onSelect: () => a.onSelect(it.id) },
      !!it.href && { key: "record", label: "Open source record", onSelect: () => navigate(it.href!) },
    ]);
    const event = it.event_id;
    const chron = chronologyEventUrl(a.code, event);
    const incident = it.incidents?.[0]?.local_id;
    const src = it.source;
    return tidy([
      { key: "details", label: "Show details", icon: <FileTextOutlined />, onSelect: () => a.onSelect(it.id) },
      src && {
        key: "source",
        label: `Open ${src.label} ${sourceWhere(src)}`,
        icon: <FilePdfOutlined />,
        onSelect: () => a.onOpenSource(src, it.cases.includes(a.code) ? a.code : (it.cases[0] ?? a.code)),
      },
      { type: "divider" },
      { key: "chronology", label: "Open in chronology", icon: <FileTextOutlined />, onSelect: () => navigate(chron) },
      newTabItem(kit, chron),
      {
        key: "map",
        label: "Open on map",
        icon: <ApartmentOutlined />,
        onSelect: () => navigate(analysisHref(a.code, "map", { ...a.ctx, event })),
      },
      !!incident && {
        key: "incident",
        label: `Open in incident ${incident}`,
        icon: <NodeIndexOutlined />,
        onSelect: () => navigate(analysisHref(a.code, "incidents", { ...a.ctx, event, incident })),
      },
      { type: "divider" },
      copyItem(kit, "copy-text", "Copy date and text", `${dateText(it.date_label) || "Undated"}: ${it.label}`),
      copyLinkItem(kit, chron, "Copy link to the event"),
    ]);
  }

  const menuFor = (id: string) => {
    const it = a.byId.get(id);
    return it ? itemsFor(it) : [];
  };
  return { menuFor, bind: (id: string) => bind(() => menuFor(id)), menu };
}

export type TimelineMenu = ReturnType<typeof useTimelineMenu>;
