import { AimOutlined, FileTextOutlined, NodeExpandOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useSourceParams } from "@caseorg/viewers/SourcePane";
import { copyItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import { appPath } from "../keyEvents/ui";
import type { GraphEdge, GraphNode } from "../api";
import { hrefTarget, meaning, nodeText } from "./model";

interface MapActions {
  nodes: Map<string, GraphNode>;
  edges: Map<string, GraphEdge>;
  roots: string[];
  pinned: Set<string>;
  onSelect: (id: string) => void;
  onExpand: (id: string) => void;
  onRemoveRoot: (id: string) => void;
  onFindFrom: (id: string) => void;
  onUnpin: (id: string) => void;
  actionsFor: (node: GraphNode) => ContextMenuItem[];
}

/**
 * One context menu for the map's records and connections (canvas and table): the same actions as the
 * Details panel's buttons. `menuFor(id)` is empty for an id that is not on the map.
 */
export function useMapMenu(a: MapActions) {
  const navigate = useNavigate();
  const src = useSourceParams();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();

  function openItems(href: string): ContextMenuItem[] {
    const url = new URL(href, window.location.origin);
    const label = url.searchParams.get("source");
    if (label) {
      const open = () =>
        src.open({
          label,
          v: Number(url.searchParams.get("v")) || 1,
          page: Number(url.searchParams.get("page")) || 1,
          anchor: Number(url.searchParams.get("anchor")) || undefined,
        });
      return [{ key: "open-record", label: "Open the source", icon: <FileTextOutlined />, onSelect: open }];
    }
    const to = appPath(href);
    return [
      { key: "open-record", label: hrefTarget(href), icon: <FileTextOutlined />, onSelect: () => navigate(to) },
      newTabItem(kit, to),
    ];
  }

  function nodeItems(n: GraphNode): ContextMenuItem[] {
    const isRoot = a.roots.includes(n.id);
    return tidy([
      { key: "details", label: "Show details", onSelect: () => a.onSelect(n.id) },
      ...(n.href ? openItems(n.href) : []),
      { type: "divider" },
      {
        key: "expand",
        label: "Expand",
        icon: <NodeExpandOutlined />,
        disabled: isRoot,
        reason: "Already a starting point",
        onSelect: () => a.onExpand(n.id),
      },
      { key: "path", label: "Find path from here", icon: <AimOutlined />, onSelect: () => a.onFindFrom(n.id) },
      isRoot && a.roots.length > 1 && {
        key: "unroot",
        label: "Remove starting point",
        onSelect: () => a.onRemoveRoot(n.id),
      },
      a.pinned.has(n.id) && { key: "unpin", label: "Unpin", icon: <PushpinOutlined />, onSelect: () => a.onUnpin(n.id) },
      ...a.actionsFor(n),
      { type: "divider" },
      copyItem(kit, "copy-label", "Copy label", n.sublabel ? `${n.label} (${n.sublabel})` : n.label),
    ]);
  }

  function edgeItems(e: GraphEdge): ContextMenuItem[] {
    const from = nodeText(a.nodes.get(e.source), e.source);
    const to = nodeText(a.nodes.get(e.target), e.target);
    const short = (t: string) => (t.length > 48 ? `${t.slice(0, 47)}…` : t);
    return [
      { key: "details", label: "Show details", onSelect: () => a.onSelect(e.id) },
      { key: "from", label: `Select ${short(from)}`, onSelect: () => a.onSelect(e.source) },
      { key: "to", label: `Select ${short(to)}`, onSelect: () => a.onSelect(e.target) },
      { type: "divider" },
      copyItem(kit, "copy-label", "Copy as text", `${from} → ${e.label || meaning(e.kind)} → ${to}`),
    ];
  }

  const menuFor = (id: string): ContextMenuItem[] => {
    const n = a.nodes.get(id);
    if (n) return nodeItems(n);
    const e = a.edges.get(id);
    return e ? edgeItems(e) : [];
  };

  return { menuFor, bind, menu };
}

export type MapMenu = ReturnType<typeof useMapMenu>;
