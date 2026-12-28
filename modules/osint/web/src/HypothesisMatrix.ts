import type { Assessment, FindingOption, HypothesisDetail } from "./hypothesisData";

interface AnalysisRow {
  finding: FindingOption;
  assessments: (Assessment | undefined)[];
}

/** A single row per finding. Leave missing assessments blank and reject conflicting snapshots. */
export function comparisonRows(hypotheses: Pick<HypothesisDetail, "links">[]): AnalysisRow[] | null {
  const rows = new Map<number, AnalysisRow>();
  for (const [index, hypothesis] of hypotheses.entries()) {
    for (const link of hypothesis.links) {
      let row = rows.get(link.finding_id);
      if (!row) {
        row = { finding: link.finding, assessments: hypotheses.map(() => undefined) };
        rows.set(link.finding_id, row);
      }
      if (row.finding.token !== link.finding.token) return null;
      row.assessments[index] = link;
    }
  }
  return Array.from(rows.values());
}
