import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useMenuKit } from "../../claims/menuKit";
import type { MatrixClaim } from "../api";
import { MapRecordDialog, type RecordDialog } from "../map/MapRecordDialog";
import { useAnalysisRecordActions } from "../recordActions";
import type { Mode } from "./Inspector";
import type { Selection } from "./IssueMatrix";
import { findLink, stepsOf } from "./matrixFind";
import { claimRowItems, elementItems, propositionItems, usePropositionActions } from "./matrixMenus";

/** The menu of the claim, an element or a proposition: the same on its row and in the details' ⋯. */
export function useMatrixRowMenu(code: string, claim: MatrixClaim, onSelect: (s: Selection) => void,
  onAsk?: (s: Selection, mode: Mode) => void) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const acts = usePropositionActions(code, onSelect);
  const recordActions = useAnalysisRecordActions(code);
  const [compare, setCompare] = useState<RecordDialog>();

  const itemsFor = (sel: Selection): ContextMenuItem[] => {
    const element = sel.kind === "element" ? claim.elements.find((e) => e.id === sel.id) : undefined;
    const link = sel.kind === "proposition" ? findLink(claim, sel.localId) : undefined;
    const proposition = link?.proposition;
    const open = () => onSelect(sel);
    const ask = (mode: Mode) => {
      onSelect(sel);
      onAsk?.(sel, mode);
    };
    const items = link ? propositionItems(kit, code, claim, link, { ...acts, open, ask })
      : element ? elementItems(element, { open, ask })
      : claimRowItems(kit, code, claim, {
        open,
        ask,
        worksheet: () => navigate(`/c/${code}/claims/${encodeURIComponent(claim.local_id)}`),
      });
    const query = new URLSearchParams({ claim: claim.local_id });
    if (element) query.set("element", String(element.id));
    if (proposition) query.set("proposition", proposition.local_id);
    const event = proposition?.event;
    const label = proposition ? `${proposition.local_id} ${proposition.text}` : element?.label ?? claim.title;
    return [
      ...items,
      { type: "divider" },
      { key: "analysis-task", label: "Create analysis task…", onSelect: () =>
        recordActions.task(label, `/c/${encodeURIComponent(code)}/analysis/matrix?${query}`) },
      ...recordActions.claimItems(claim.local_id, element?.id, proposition?.id,
        element ? stepsOf(element) : proposition ? [] : stepsOf(claim)),
      ...(event ? [{ key: "compare-event-accounts", label: "Compare event accounts…", onSelect: () =>
        setCompare({ mode: "compare", code, node: { id: `event:${event.id}`, label: event.description } }) }] : []),
    ];
  };
  const dialog = compare && <MapRecordDialog dialog={compare} nodes={[]} onClose={() => setCompare(undefined)} />;
  return { itemsFor, dialog, acts };
}
