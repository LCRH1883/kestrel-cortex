import { investigationUrl } from "./data";
import type { Region } from "./evidenceData";
import type { FindingRepeat, PreviewRepeat, Reliability } from "./sourceReviewData";

export type CitationRole = "supports" | "contradicts" | "qualifies";
type CaptureSide = "baseline" | "comparison";
interface CitationRelation {
  role: CitationRole;
  capture_side?: CaptureSide;
}
export function citationLabel(citation: CitationRelation) {
  if (!citation.capture_side) return citation.role;
  const capture = citation.capture_side === "baseline" ? "Baseline capture" : "Comparison capture";
  return citation.role === "supports" ? capture : `${capture} · ${citation.role}`;
}
export type Confidence = "unassessed" | "low" | "medium" | "high";
export interface FindingCitation extends CitationRelation {
  anchor_id: number; original_id: number; filename: string; locator: string; reliability: Reliability;
}
export interface Finding {
  id: number; title: string; body: string; confidence: Confidence; rationale: string; review_date: string | null;
  citations: FindingCitation[]; repeats: FindingRepeat[];
}
export interface ReportRevision { id: number; title: string; created_at: string; download_url: string }
export interface ReportFigure {
  heading: string; caption: string;
  nodes: [number, number][]; edges: [number, number][];
  rows: { text: string; refs: number[] }[];
}
export interface Preview {
  summary?: string;
  figures?: ReportFigure[];
  title: string; preview_token: string;
  // Early frozen revisions predate review dates, reliability and repeat detection.
  findings: { id: number; title: string; body: string; confidence: Confidence; rationale: string; review_date?: string | null; citations: (CitationRelation & { number: number })[] }[];
  sources: { number: number; anchor_id: number; original_id: number; filename: string; sha256: string; source_url: string; captured_at: string; publisher: string; published_at: string | null; version: number; locator: string; excerpt: string; reliability?: Reliability; region?: Region }[];
  repeats?: PreviewRepeat[];
}
export const findingsKey = (id: number) => ["investigations", id, "findings"] as const;
export const reportsKey = (id: number) => ["investigations", id, "reports"] as const;
export const findingUrl = (id: number, findingId: number) => analysisUrl(id, "findings") + "&finding=" + findingId;
export const reportUrl = (id: number, revision: number) => analysisUrl(id, "reports") + "&revision=" + revision;
export const analysisUrl = (id: number, view: "reports" | "findings") => `${investigationUrl(id)}?view=${view}`;
