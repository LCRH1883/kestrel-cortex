import { investigationUrl } from "./data";
import type { Comparison, ReportChange } from "./archiveComparisonData";
import type { Original } from "./evidenceData";

export interface FileComparison {
  mode: "files";
  left: Original; right: Original;
  page: number; other_page: number;
  changed_pages: number[];
  same_series: boolean;
  report_changes: ReportChange[];
  text: Comparison["text"];
}

export function comparisonUrl(id: number, left?: number, right?: number, page?: number, otherPage?: number) {
  const params = new URLSearchParams({ view: "compare-files" });
  if (left) params.set("left", String(left));
  if (right) params.set("right", String(right));
  if (page) params.set("page", String(page));
  if (otherPage) params.set("other_page", String(otherPage));
  return investigationUrl(id, "evidence") + "?" + params;
}
