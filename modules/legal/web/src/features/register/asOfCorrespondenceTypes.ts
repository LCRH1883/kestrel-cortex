// Letters, emails and requests as they stood on a chosen day.

export interface ReconstructedCorrespondenceVersion {
  id: number;
  version_number: number;
  stage: string;
  stage_label: string;
  dated_on: string | null;
  summary: string;
  evidence_label: string | null;
  evidence_version: number | null;
}

export interface ReconstructedCorrespondenceEntry {
  id: number;
  channel: string;
  channel_label: string;
  direction: string;
  direction_label: string;
  subject: string;
  delivery_method: string;
  delivery_method_label: string;
  classification: string;
  classification_label: string;
  effective_date: string | null;
  correspondence_date: string | null;
  signed_on: string | null;
  sent_on: string | null;
  status_as_of: string;
  status_as_of_label: string;
  source_email: { label: string; title: string } | null;
  promoted_evidence: { label: string; title: string } | null;
  versions_as_of: ReconstructedCorrespondenceVersion[];
}

export interface ReconstructedUndatedCorrespondenceEntry {
  id: number;
  channel: string;
  channel_label: string;
  direction: string;
  direction_label: string;
  subject: string;
  classification: string;
  classification_label: string;
  source_email: { label: string; title: string } | null;
  promoted_evidence: { label: string; title: string } | null;
  status: "undated";
  reason: string;
}

export interface ReconstructedRequestActivitySource {
  entry_id: number;
  subject: string;
  email_label?: string;
  version_id?: number;
  version_number?: number;
  evidence_label?: string;
  evidence_version?: number;
}

export interface ReconstructedRequestActivity {
  id: number;
  kind: string;
  kind_label: string;
  recorded_date: string | null;
  created_at: string;
  source: ReconstructedRequestActivitySource | null;
}

export interface ReconstructedCorrespondenceRequest {
  id: number;
  origin_id: number;
  origin_subject: string;
  origin_source_email: { label: string; title: string } | null;
  subject: string;
  responsible_party: string;
  asked_on: string | null;
  deadline: string | null;
  deadline_source: string;
  status_as_of: "open" | "partial" | "closed";
  status_as_of_label: string;
  current_status: "open" | "partial" | "closed";
  current_status_label: string;
  activities_as_of: ReconstructedRequestActivity[];
}

export interface ReconstructedEmailAttachment {
  evidence_label: string;
  filename: string;
}

export interface ReconstructedEmailCorrespondence {
  id: number;
  evidence_label: string;
  subject: string;
  sender: string;
  recipients: string[];
  effective_date: string | null;
  sent_at: string | null;
  direction: string;
  direction_label: string;
  attachment_count: number;
  attachments: ReconstructedEmailAttachment[];
}

export interface ReconstructedUndatedEmailCorrespondence {
  id: number;
  evidence_label: string;
  subject: string;
  sender: string;
  recipients: string[];
  direction: string;
  direction_label: string;
  attachment_count: number;
  attachments: ReconstructedEmailAttachment[];
  status: "undated";
  reason: string;
}
