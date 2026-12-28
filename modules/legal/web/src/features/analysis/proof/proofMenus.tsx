import { AimOutlined, FileSearchOutlined, FileTextOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { copyItem, newTabItem, tidy, useMenuKit } from "../../claims/menuKit";
import { edgeText, nodeLine } from "./nodes";
import type { ProofEdge, ProofNode } from "./types";

interface ProofActions {
  nodes: Map<string, ProofNode>;
  edges: ProofEdge[];
  pinned: Record<string, unknown>;
  onSelect: (id: string) => void;
  onUnpin: (id: string) => void;
  /** Shows only one element, argument or step and what it touches. */
  onScope: (kind: "element" | "argument" | "inference", id: string) => void;
  onOpenSource: (s: NonNullable<ProofNode["source"]>) => void;
}

/**
 * One context menu for the proof map's records and connections (canvas and table): the inspector's
 * open actions, unpin, and copy. `menuFor(id)` is empty for an id not on the map.
 */
export function useProofMenu(a: ProofActions) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();

  function nodeItems(n: ProofNode): ContextMenuItem[] {
    return tidy([
      { key: "details", label: "Show details", icon: <FileTextOutlined />, onSelect: () => a.onSelect(n.id) },
      n.kind === "inference" && !!n.record.local_id && {
        key: "only", label: "Show only this step", icon: <AimOutlined />, onSelect: () => a.onScope("inference", n.record.local_id!),
      },
      !!n.source && {
        key: "source",
        label: "Open the source",
        icon: <FileSearchOutlined />,
        onSelect: () => a.onOpenSource(n.source!),
      },
      !!n.href && { key: "record", label: "Open the record", icon: <FileTextOutlined />, onSelect: () => navigate(n.href!) },
      !!n.href && newTabItem(kit, n.href),
      { type: "divider" },
      a.pinned[n.id] != null && {
        key: "unpin",
        label: "Unpin",
        icon: <PushpinOutlined />,
        onSelect: () => a.onUnpin(n.id),
      },
      { type: "divider" },
      !!n.record.local_id && copyItem(kit, "copy-id", `Copy ${n.record.local_id}`, n.record.local_id),
      copyItem(kit, "copy-label", "Copy label", nodeLine(n, n.id)),
    ]);
  }

  function edgeItems(e: ProofEdge): ContextMenuItem[] {
    const from = nodeLine(a.nodes.get(e.source), e.source);
    const to = nodeLine(a.nodes.get(e.target), e.target);
    return tidy([
      { key: "details", label: "Show details", icon: <FileTextOutlined />, onSelect: () => a.onSelect(e.id) },
      { key: "from", label: "Select the start", onSelect: () => a.onSelect(e.source) },
      { key: "to", label: "Select the end", onSelect: () => a.onSelect(e.target) },
      { type: "divider" },
      copyItem(kit, "copy-text", "Copy connection", `${from} → ${edgeText(e)} → ${to}`),
    ]);
  }

  const menuFor = (id: string): ContextMenuItem[] => {
    const n = a.nodes.get(id);
    if (n) return nodeItems(n);
    const e = a.edges.find((x) => x.id === id);
    return e ? edgeItems(e) : [];
  };
  return { bind, menu, menuFor };
}

export type ProofMenu = ReturnType<typeof useProofMenu>;
