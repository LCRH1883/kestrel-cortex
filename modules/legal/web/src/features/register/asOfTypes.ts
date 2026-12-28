// The whole register as it stood on a chosen day.
import type {
  ReconstructedCorrespondenceEntry,
  ReconstructedCorrespondenceRequest,
  ReconstructedEmailAttachment,
  ReconstructedEmailCorrespondence,
  ReconstructedRequestActivitySource,
  ReconstructedUndatedCorrespondenceEntry,
  ReconstructedUndatedEmailCorrespondence,
} from "./asOfCorrespondenceTypes";
import type {
  DocumentFamilyBranch,
  ReconstructedBranchSummary,
  ReconstructedClaimAsOf,
  ReconstructedFamilyEntry,
  ReconstructedLegacyPleading,
  ReconstructedNotYetExistedFamily,
  ReconstructedOperativeFamily,
  ReconstructedUndatedFamily,
  ReconstructedUndatedLegacyPleading,
  ReconstructedVersionFile,
} from "./asOfFamilyTypes";
import type { ProceduralEventRow } from "./registerTypes";

export type ReconstructedActivityCategory = "filing" | "event" | "correspondence" | "request";

export interface ReconstructedActivityItem {
  activity_id: string;
  date: string;
  category: ReconstructedActivityCategory;
  kind: string;
  kind_label: string;
  label: string;
  title: string;
  family_id?: number | null;
  family_label?: string | null;
  branch?: DocumentFamilyBranch | null;
  branch_label?: string;
  version_id?: number | null;
  version_number?: number | null;
  role?: string;
  role_label?: string;
  is_operative_as_of?: boolean;
  evidence?: { label: string; title?: string; version: number } | null;
  version_files?: ReconstructedVersionFile[];
  actor_label?: string;
  proof?: { label: string; version: number } | null;
  source_correspondence?: { label: string; title: string } | null;
  entry_id?: number;
  source_email?: { label: string; title: string } | null;
  promoted_evidence?: { label: string; title: string } | null;
  direction?: string;
  direction_label?: string;
  channel?: string;
  channel_label?: string;
  request_id?: number;
  origin_id?: number;
  responsible_party?: string;
  status_as_of?: string;
  source?: ReconstructedRequestActivitySource | null;
  email_id?: number;
  evidence_label?: string;
  sender?: string;
  recipients?: string[];
  attachment_count?: number;
  attachments?: ReconstructedEmailAttachment[];
}

export interface RegisterAsOfSummary {
  operative_family_count: number;
  undated_family_count: number;
  not_yet_existed_family_count: number;
  operative_paragraph_count: number;
  claims_as_of_count: number;
  as_of_event_count: number;
  proceeding_event_count: number;
  correspondence_entry_count: number;
  undated_correspondence_entry_count: number;
  correspondence_request_count: number;
  correspondence_email_count: number;
  undated_correspondence_email_count: number;
  legacy_pleading_count: number;
  undated_legacy_pleading_count: number;
  activity_count: number;
}

export interface RegisterAsOfResponse {
  proceeding: string;
  as_of_date: string;
  family_id: number | null;
  branch: DocumentFamilyBranch | null;
  legacy_unsupported_branches: DocumentFamilyBranch[];
  summary: RegisterAsOfSummary;
  branch_summary: ReconstructedBranchSummary[];
  families: ReconstructedOperativeFamily[];
  undated_families: ReconstructedUndatedFamily[];
  not_yet_existed_families: ReconstructedNotYetExistedFamily[];
  claims_as_of: ReconstructedClaimAsOf[];
  proceeding_events: ProceduralEventRow[];
  correspondence_entries_as_of: ReconstructedCorrespondenceEntry[];
  undated_correspondence_entries: ReconstructedUndatedCorrespondenceEntry[];
  correspondence_requests_as_of: ReconstructedCorrespondenceRequest[];
  correspondence_emails_as_of: ReconstructedEmailCorrespondence[];
  undated_correspondence_emails: ReconstructedUndatedEmailCorrespondence[];
  legacy_pleadings_as_of: ReconstructedLegacyPleading[];
  undated_legacy_pleadings: ReconstructedUndatedLegacyPleading[];
  activity_timeline_as_of: ReconstructedActivityItem[];
}

export interface DocumentFamilyAsOfResponse extends RegisterAsOfResponse {
  family_id: number;
  family: ReconstructedFamilyEntry;
}
