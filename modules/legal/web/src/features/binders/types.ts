// Types mirroring server/binders/api.py and services.py.

export type Interpretation =
  | "PDF page"
  | "printed page label"
  | "physical leaf"
  | "physical leaf or printed page label";

export type LeafKind = "source" | "cover" | "insert" | "blank";

export interface ClaimUse {
  claim?: string;
  local_id?: string;
  title?: string;
}

export interface Candidate {
  leaf_id: number;
  edition_id: number;
  edition: number;
  binder_id: number;
  binder: string;
  frozen: boolean;
  volume: number;
  tab: string;
  leaf: number;
  printed_label: string;
  leaf_kind: LeafKind;
  note: string;
  label: string | null;
  title: string | null;
  alias: string | null;
  aliases: string[];
  version: number | null;
  source_page: number | null;
  passage: boolean;
  interpretation?: Interpretation;
  claim_uses?: ClaimUse[];
}

export interface AliasRow {
  id: number;
  label: string;
  namespace: string;
  issuer: string;
  notes: string;
  evidence_label?: string;
  evidence_title?: string;
}

export interface ResolveResult {
  kind: "forward" | "reverse" | "ambiguous" | "none";
  query: string;
  interpretation: Interpretation | null;
  message: string;
  candidates: Candidate[];
  matched?: { type: string; text: string; hearing?: string; status?: string };
  item?: {
    label: string;
    title: string;
    aliases: AliasRow[];
    versions: number[];
    version: number | null;
    page: number | null;
    claim_uses: ClaimUse[];
  };
}

export interface EditionSummary {
  id: number;
  binder_id: number;
  number: number;
  status: "draft" | "frozen";
  frozen: boolean;
  frozen_at: string | null;
  frozen_by: string | null;
  manifest_sha256: string;
  print_settings: Record<string, unknown>;
  leaf_count: number;
  volumes: number[];
  created_at: string;
}

export type RecordProfile =
  | "private_prep"
  | "paper_app_record"
  | "pd72_electronic"
  | "petition_record"
  | "condensed_book"
  | "trial_record"
  | "trial_doc_book";

export interface ProfileGuidance {
  label: string;
  rule_ref: string;
  audience_default: "private" | "shareable";
  required_sections: string[];
  excluded_items: string[];
}

export const RECORD_PROFILE_OPTIONS: {
  value: RecordProfile;
  label: string;
  audienceDefault: "private" | "shareable";
}[] = [
  { value: "private_prep", label: "Private preparation binder", audienceDefault: "private" },
  { value: "paper_app_record", label: "Ordinary paper application record (Rule 8-1(15))", audienceDefault: "shareable" },
  { value: "pd72_electronic", label: "Electronic application record (PD-72 pilot)", audienceDefault: "shareable" },
  { value: "petition_record", label: "Petition record (Rule 16-1(11))", audienceDefault: "shareable" },
  { value: "condensed_book", label: "Condensed book (PD-75)", audienceDefault: "shareable" },
  { value: "trial_record", label: "Trial record (Rule 12-3)", audienceDefault: "shareable" },
  { value: "trial_doc_book", label: "Trial document book / authorities (Part 12)", audienceDefault: "shareable" },
];

export interface BinderRow {
  id: number;
  title: string;
  purpose: string;
  hearing: string;
  audience: "private" | "shareable";
  audience_label: string;
  record_profile: RecordProfile;
  record_profile_label: string;
  profile_guidance: ProfileGuidance;
  editions: EditionSummary[];
}

export interface IndexRow {
  leaf_id: number;
  volume: number;
  tab: string;
  leaf: number;
  printed_label: string;
  kind: LeafKind;
  evidence_label: string | null;
  alias: string | null;
  title: string;
  version: number | null;
  source_page: number | null;
  note: string;
  available: boolean;
  /** Court-shared draft editions only: why this copy would stop the edition being frozen. */
  sharing_problem?: string | null;
}

export interface EditionDetail extends EditionSummary {
  leaves: IndexRow[];
  binder: Omit<BinderRow, "editions">;
}

export interface EditionIndex {
  proceeding: { code: string; title: string; court_file_number: string };
  binder: {
    id: number;
    title: string;
    purpose: string;
    hearing: string;
    audience: string;
    audience_label: string;
    record_profile?: RecordProfile;
    record_profile_label?: string;
    profile_guidance?: ProfileGuidance;
  };
  edition: { id: number; number: number; status: string; frozen_at: string | null; manifest_sha256: string };
  rows: IndexRow[];
}

export const LEAF_KIND_LABEL: Record<LeafKind, string> = {
  source: "Source page",
  cover: "Cover or tab sheet",
  insert: "Inserted sheet",
  blank: "Blank leaf",
};

export { readerUrl } from "@caseorg/ui/links/urls";

export function claimId(use: ClaimUse): string | undefined {
  return use.local_id ?? use.claim;
}

export type ExhibitStatus = "proposed" | "marked" | "withdrawn";

export interface ExhibitRow {
  id: number;
  designation: string;
  hearing: string;
  status: ExhibitStatus;
  date: string | null;
  evidence_label: string;
  version: number | null;
}

export const EXHIBIT_STATUS_LABEL: Record<ExhibitStatus, string> = {
  proposed: "Proposed",
  marked: "Marked",
  withdrawn: "Withdrawn",
};
