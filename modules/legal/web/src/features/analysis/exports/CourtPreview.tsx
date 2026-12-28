import { PanelSection } from "@caseorg/ui/shell/parts";
import type { LinkedRow, SnapshotData } from "./types";

const Linked = ({ rows }: { rows: LinkedRow[] }) =>
  rows.length === 0 ? <span className="an-none">—</span> : (
    <ul className="ex-list">
      {rows.map((r, i) => <li key={i}>{[r.label, r.review, r.note].filter(Boolean).join(" · ")}</li>)}
    </ul>
  );

/** The relief and court rulings frozen in a proof export. */
export function CourtPreview({ proof }: { proof: NonNullable<SnapshotData["proof"]> }) {
  const relief = proof.relief ?? [];
  const rulings = proof.rulings ?? [];
  return (
    <>
      {relief.length > 0 && (
        <PanelSection title="Relief sought" count={relief.length}>
          <div className="ex-table">
            <table aria-label="Relief sought">
              <thead><tr>{["Relief", "Result sought", "Claims", "Legal basis", "Factual basis"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>
                {relief.map((r) => (
                  <tr key={r.local_id}>
                    <td><span className="id">{r.local_id}</span> {r.kind_label}{r.status && <div className="cl-meta">{r.status}</div>}</td>
                    <td>
                      {r.wording}
                      {r.amount && <div className="num">{r.amount}</div>}
                      {r.calculation && <div className="cl-meta">How it is worked out: {r.calculation}</div>}
                    </td>
                    <td>{r.claims.join("; ") || "—"}</td>
                    <td><Linked rows={r.legal} /></td>
                    <td><Linked rows={r.factual} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PanelSection>
      )}
      {rulings.length > 0 && (
        <PanelSection title="Findings and rulings made by the court" count={rulings.length}>
          <p className="an-note an-pad">Each row quotes an order or reasons. The last column is somebody's link, not part of the ruling.</p>
          <div className="ex-table">
            <table aria-label="Findings and rulings made by the court">
              <thead><tr>{["Kind", "The court's words", "Where", "Scope and context", "Linked to"].map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
              <tbody>
                {rulings.map((r, i) => (
                  <tr key={i}>
                    <td>{r.kind_label}</td>
                    <td>{r.text}</td>
                    <td>{r.where}</td>
                    <td>Scope: {r.scope}<div className="cl-meta">{r.context}</div></td>
                    <td><Linked rows={r.links} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </PanelSection>
      )}
    </>
  );
}
