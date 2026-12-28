import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { LockOutlined } from "@caseorg/ui/icons";
import { StatusChip } from "@caseorg/ui/shell/parts";

export function useEditionRefresh(code: string, editionId: number | null) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["binder-edition", code, editionId] });
    qc.invalidateQueries({ queryKey: ["binders", code] });
    qc.invalidateQueries({ queryKey: ["binder-resolve", code] });
  };
}

/** Frozen (a lock and the word) or Draft. `plain` leaves out the pill, for a list row. */
export function EditionState({ frozen, plain }: { frozen: boolean; plain?: boolean }) {
  if (plain) return <span className="bl-state">{frozen && <LockOutlined aria-hidden />}{frozen ? "Frozen" : "Draft"}</span>;
  return frozen ? <span className="status-chip bl-frozen">Frozen</span> : <StatusChip tone="info">Draft</StatusChip>;
}

export function location(r: { volume: number; tab: string; leaf: number }) {
  return `Vol ${r.volume} · Tab ${r.tab || "–"} · leaf ${r.leaf}`;
}

export const leaves = (n: number) => `${n} ${n === 1 ? "leaf" : "leaves"}`;

export function Field({ label, htmlFor, children, wide }: { label: string; htmlFor: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className={`u4-field${wide ? " u4-wide" : ""}`}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
    </div>
  );
}
