import { useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { Matrix, MatrixClaim } from "../api";
import { ElementForm, PositionForm, PropositionForm } from "./forms";
import type { Selection } from "./IssueMatrix";
import { ClaimView, ElementView, PropositionView } from "./MatrixDetails";
import { findLink } from "./matrixFind";
import type { MatrixRequest } from "./matrixMenus";

export type Mode =
  | { kind: "view" }
  | { kind: "edit" }
  | { kind: "add-element"; parentId: number | null }
  | { kind: "add-proposition"; elementId: number | null }
  | { kind: "add-position" };

interface Props {
  code: string;
  matrix: Matrix;
  claim: MatrixClaim;
  selected: Selection;
  onSelect: (s: Selection) => void;
  /** A form asked for from a row's context menu; opened once its row is the selection. */
  request?: MatrixRequest;
}

/** Right panel "Details": what is selected in the matrix, with its edit forms docked here (no modals). */
export function Inspector({ code, matrix, claim, selected, onSelect, request }: Props) {
  const [mode, setMode] = useState<Mode>({ kind: "view" });
  const [modeKey, setModeKey] = useState("");
  const [asked, setAsked] = useState(0);
  const key = JSON.stringify(selected);
  // A form belongs to the record it was opened on.
  if (modeKey !== key) {
    setModeKey(key);
    if (mode.kind !== "view") setMode({ kind: "view" });
  } else if (request && request.n !== asked && JSON.stringify(request.sel) === key) {
    setAsked(request.n);
    setMode(request.mode);
  }
  const parties = matrix.parties;
  const ask = (sel: Selection, next: Mode) => {
    if (JSON.stringify(sel) === key) setMode(next);
  };
  const view = { code, claim, onSelect, ask };
  const done = () => setMode({ kind: "view" });

  if (mode.kind === "add-element")
    return (
      <PanelSection title={mode.parentId ? "New sub-element" : `New element of ${claim.local_id}`}>
        <ElementForm code={code} claim={claim.local_id} parentId={mode.parentId} parties={parties} onDone={done} />
      </PanelSection>
    );
  if (mode.kind === "add-proposition")
    return (
      <PanelSection title="New proposition">
        <PropositionForm
          code={code}
          claim={claim.local_id}
          elements={claim.elements}
          parties={parties}
          defaultElementId={mode.elementId}
          onDone={(id) => {
            done();
            if (id) onSelect({ kind: "proposition", localId: id });
          }}
        />
      </PanelSection>
    );

  if (selected.kind === "element") {
    const e = claim.elements.find((x) => x.id === selected.id);
    if (!e) return <ClaimView {...view} />;
    if (mode.kind === "edit")
      return (
        <PanelSection title="Edit element">
          <ElementForm code={code} claim={claim.local_id} element={e} parties={parties} onDone={done} />
        </PanelSection>
      );
    return <ElementView {...view} element={e} />;
  }

  if (selected.kind === "proposition") {
    const link = findLink(claim, selected.localId);
    if (!link) return <ClaimView {...view} />;
    const p = link.proposition;
    if (mode.kind === "edit")
      return (
        <PanelSection title={`Edit ${p.local_id}`}>
          <PropositionForm code={code} claim={claim.local_id} elements={claim.elements} parties={parties} proposition={p}
            onDone={done} />
        </PanelSection>
      );
    if (mode.kind === "add-position")
      return (
        <PanelSection title={`Position on ${p.local_id}`}>
          <PositionForm code={code} localId={p.local_id} parties={parties} paragraphs={claim.pleaded} onDone={done} />
        </PanelSection>
      );
    return <PropositionView {...view} link={link} />;
  }
  return <ClaimView {...view} />;
}
