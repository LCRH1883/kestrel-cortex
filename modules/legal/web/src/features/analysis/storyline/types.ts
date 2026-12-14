/**
 * Shared contracts: pattern hypotheses and the storyline view (lanes and edge overlays over time for a focal
 * entity). Endpoints under /api/proceedings/<code>/analysis/.
 * A pattern is a hypothesis with reviewed criteria, never a finding; lanes show recorded links, not causation.
 */

export type PatternStatus = "proposed" | "under_review" | "reviewed" | "set_aside";
export type MemberRelation = "candidate" | "reviewed" | "counterexample" | "context";

export interface PatternSummary {
  id: number;
  local_id: string; // PAT-1
  label: string;
  status: PatternStatus;
  status_label: string;
  claim: string | null; // claim local id
  proponent: { id: number; name: string } | null;
  counts: Partial<Record<MemberRelation, number>>; // visible members only
  span: { date_label: string; uncertain?: boolean } | null; // earliest to latest visible member date, precision-honest
  revision: number;
}

export interface PatternMemberRow {
  id: number;
  relation: MemberRelation;
  relation_label: string;
  target:
    | { kind: "event"; id: number; description: string; date_label: string; precision: string }
    | { kind: "incident"; id: number; local_id: string; label: string; date_label: string };
  explanation: string;
  source: { anchor_id: number; label: string; href: string } | null; // cited passage, when visible
}

export interface PatternDetail extends PatternSummary {
  proposition: string;
  criteria: string;
  rationale: string;
  members: PatternMemberRow[]; // visible members only, chronological
  source_origins: number; // distinct origins among members' cited passages (count_sources)
  notice: string; // "A hypothesis with review criteria; not a finding of coordinated conduct."
}

export type StorylineFocus = "party" | "incident" | "pattern";

export interface StorylineItem {
  id: string; // "event:12" — the same id as on the timeline
  event_id: number;
  lane: string; // lane id
  label: string;
  start: string; // ISO date/datetime placement (same rules as the timeline)
  end: string | null;
  display: "point" | "range";
  date_label: string;
  precision: string;
  uncertain: boolean; // month/year precision or a "between" range: hatched + text
  role: string; // the focal entity's role in this item, in words ("Lee: witness", "Reviewed instance", "core")
  disputed: boolean;
  cases: string[];
  range_meaning?: "lasted" | "between" | "" | null;
  time?: string | null;
  timezone?: string;
  date_text?: string;
}

export interface StorylineLink {
  id: string; // relation edge id from the projection, e.g. "rel:5"
  from: string; // item id
  to: string;
  kind: string;
  label: string; // "Contributed to (proposed, disputed)"
  cases?: string[];
}

export interface StorylineResponse {
  focus: { kind: StorylineFocus; id: string | number; label: string };
  cases: string[];
  mode: "union" | "strict";
  lanes: { id: string; label: string; order: number; note?: string }[];
  items: StorylineItem[];
  links: StorylineLink[]; // eligible relations between items on the storyline
  changes: { date_label: string; text: string }[]; // plain list of relationship changes over time for the focus
  undated: StorylineItem[]; // never given a numeric position
  truncated: boolean;
  notice: string;
}
