export type Reliability = "unassessed" | "low" | "medium" | "high";
export const reliabilityLabels: Record<Reliability, string> = {
  unassessed: "Unassessed", low: "Low", medium: "Medium", high: "High",
};

export interface SourceAssessment {
  rating: Reliability;
  rationale: string;
  origin: string;
  updated_at: string | null;
  assessed_by: string | null;
}

export const repeatLabels = {
  identical_file: "Identical file bytes",
  matching_text: "Matching source text",
  shared_text: "Matching passage in source text",
  shared_passage: "Matching cited passage",
  declared_origin: "Analyst-identified common origin",
  capture_series: "Versions in the same capture series",
};
export type RepeatReason = keyof typeof repeatLabels;

export interface SourceMatch {
  id: number; title: string; filename: string; version: number; reasons: RepeatReason[];
}
export interface FindingRepeat {
  reason: RepeatReason; label: string; original_ids: number[];
}
export interface PreviewRepeat {
  reason: RepeatReason; label: string; source_numbers: number[];
}
