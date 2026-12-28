import type { PinpointBody } from "./pinpoint";
import type { RequirementBody } from "./requirementTypes";
import type { ClaimSide } from "@caseorg/api-client/api";

export type ApplicationRoute =
  | "rule_8_1"
  | "consent_8_3"
  | "without_notice_8_4"
  | "short_notice_8_5"
  | "written_8_6"
  | "summary_trial_9_7"
  | "petition_16_1"
  | "other";

export type ApplicationStatus =
  | "preparing"
  | "served"
  | "set"
  | "heard"
  | "decided"
  | "adjourned"
  | "withdrawn"
  | "resolved";

export type RequestDisposition =
  | "pending"
  | "granted"
  | "granted_modified"
  | "refused"
  | "adjourned"
  | "withdrawn"
  | "reserved"
  | "other";

export type ResponseStance = "consents" | "opposes" | "no_position" | "partly" | "no_response";

export type MaterialRole =
  | "notice"
  | "response"
  | "supporting_affidavit"
  | "previously_filed_affidavit"
  | "reply_affidavit"
  | "hearing_notice"
  | "draft_order"
  | "written_argument"
  | "authorities"
  | "other";

export type MaterialFilingStatus = "draft" | "served_unfiled" | "filed" | "relied_on" | "excluded";

export type HearingStatus =
  | "proposed"
  | "reserved"
  | "set"
  | "heard"
  | "adjourned_date"
  | "adjourned_generally"
  | "reset"
  | "removed"
  | "consent_resolved"
  | "continued"
  | "decision_reserved";

export type SourceQuality =
  | "provisional_note"
  | "clerk_note"
  | "transcript"
  | "endorsement"
  | "reasons"
  | "entered_order";

export type OrderTermKind =
  | "operative_term"
  | "factual_finding"
  | "legal_ruling"
  | "observation"
  | "direction";

export type OrderTermStatus =
  | "active"
  | "complied"
  | "breach_alleged"
  | "extended"
  | "varied"
  | "stayed"
  | "satisfied"
  | "appealed"
  | "replaced"
  | "set_aside";

export interface OptionItem<T extends string = string> {
  value: T;
  label: string;
}

export const ROUTE_OPTIONS: OptionItem<ApplicationRoute>[] = [
  { value: "rule_8_1", label: "Rule 8-1" },
  { value: "consent_8_3", label: "Rule 8-3 Consent" },
  { value: "without_notice_8_4", label: "Rule 8-4 Without notice" },
  { value: "short_notice_8_5", label: "Rule 8-5 Short notice" },
  { value: "written_8_6", label: "Rule 8-6 Written submissions" },
  { value: "summary_trial_9_7", label: "Rule 9-7 Summary trial" },
  { value: "petition_16_1", label: "Rule 16-1 Petition" },
  { value: "other", label: "Other" },
];

export const APPLICATION_STATUS_OPTIONS: OptionItem<ApplicationStatus>[] = [
  { value: "preparing", label: "Preparing" },
  { value: "served", label: "Served" },
  { value: "set", label: "Set" },
  { value: "heard", label: "Heard" },
  { value: "decided", label: "Decided" },
  { value: "adjourned", label: "Adjourned" },
  { value: "withdrawn", label: "Withdrawn" },
  { value: "resolved", label: "Resolved" },
];

export const REQUEST_DISPOSITION_OPTIONS: OptionItem<RequestDisposition>[] = [
  { value: "pending", label: "Pending" },
  { value: "granted", label: "Granted" },
  { value: "granted_modified", label: "Granted with modifications" },
  { value: "refused", label: "Refused" },
  { value: "adjourned", label: "Adjourned" },
  { value: "withdrawn", label: "Withdrawn" },
  { value: "reserved", label: "Reserved" },
  { value: "other", label: "Other" },
];

export const RESPONSE_STANCE_OPTIONS: OptionItem<ResponseStance>[] = [
  { value: "consents", label: "Consents" },
  { value: "opposes", label: "Opposes" },
  { value: "no_position", label: "No position" },
  { value: "partly", label: "Partly consents / opposes" },
  { value: "no_response", label: "No response" },
];

export const MATERIAL_ROLE_OPTIONS: OptionItem<MaterialRole>[] = [
  { value: "notice", label: "Notice of application" },
  { value: "response", label: "Application response" },
  { value: "supporting_affidavit", label: "Supporting affidavit" },
  { value: "previously_filed_affidavit", label: "Previously filed affidavit" },
  { value: "reply_affidavit", label: "Reply affidavit" },
  { value: "hearing_notice", label: "Notice of hearing" },
  { value: "draft_order", label: "Draft order" },
  { value: "written_argument", label: "Written argument" },
  { value: "authorities", label: "Book of authorities" },
  { value: "other", label: "Other material" },
];

export const MATERIAL_STATUS_OPTIONS: OptionItem<MaterialFilingStatus>[] = [
  { value: "draft", label: "Draft" },
  { value: "served_unfiled", label: "Served (unfiled)" },
  { value: "filed", label: "Filed" },
  { value: "relied_on", label: "Relied on" },
  { value: "excluded", label: "Excluded" },
];

export const HEARING_STATUS_OPTIONS: OptionItem<HearingStatus>[] = [
  { value: "proposed", label: "Proposed" },
  { value: "reserved", label: "Reserved" },
  { value: "set", label: "Set" },
  { value: "heard", label: "Heard" },
  { value: "adjourned_date", label: "Adjourned to date" },
  { value: "adjourned_generally", label: "Adjourned generally" },
  { value: "reset", label: "Reset" },
  { value: "removed", label: "Removed" },
  { value: "consent_resolved", label: "Resolved by consent" },
  { value: "continued", label: "Continued" },
  { value: "decision_reserved", label: "Decision reserved" },
];

export const SOURCE_QUALITY_OPTIONS: OptionItem<SourceQuality>[] = [
  { value: "provisional_note", label: "Provisional note" },
  { value: "clerk_note", label: "Clerk's note" },
  { value: "transcript", label: "Transcript" },
  { value: "endorsement", label: "Endorsement" },
  { value: "reasons", label: "Reasons for judgment" },
  { value: "entered_order", label: "Entered order" },
];

export const ORDER_TERM_KIND_OPTIONS: OptionItem<OrderTermKind>[] = [
  { value: "operative_term", label: "Operative term" },
  { value: "factual_finding", label: "Factual finding" },
  { value: "legal_ruling", label: "Legal ruling" },
  { value: "observation", label: "Observation" },
  { value: "direction", label: "Direction" },
];

export const ORDER_TERM_STATUS_OPTIONS: OptionItem<OrderTermStatus>[] = [
  { value: "active", label: "Active" },
  { value: "complied", label: "Complied" },
  { value: "breach_alleged", label: "Breach alleged" },
  { value: "extended", label: "Extended" },
  { value: "varied", label: "Varied" },
  { value: "stayed", label: "Stayed" },
  { value: "satisfied", label: "Satisfied" },
  { value: "appealed", label: "Appealed" },
  { value: "replaced", label: "Replaced" },
  { value: "set_aside", label: "Set aside" },
];

export function labelFor<T extends string>(options: readonly OptionItem<T>[], value: string | null | undefined, serverLabel?: string): string {
  if (serverLabel) return serverLabel;
  if (!value) return "—";
  return options.find((o) => o.value === value)?.label ?? value.replace(/_/g, " ");
}

export interface PartyRef {
  id: number;
  name: string;
  short_name?: string;
  role?: string;
  role_label?: string;
}

export interface FamilyRef {
  id: number;
  display_label: string;
  official_title?: string;
}

export interface RequestResponsePositionItem {
  id: number;
  respondent_id?: number;
  respondent?: PartyRef | null;
  respondent_name?: string;
  stance: ResponseStance | string;
  stance_label?: string;
  source_version_id?: number | null;
  passage_ref?: string;
  notes?: string;
}

export interface ApplicationRequestItem {
  id: number;
  order_index?: number;
  summary: string;
  exact_text?: string;
  factual_basis?: string;
  legal_basis?: string;
  draft_order_terms?: string;
  speaking_notes?: string;
  disposition: RequestDisposition | string;
  disposition_label?: string;
  claim_id?: number | null;
  claim?: { id: number; local_id: string; title: string } | null;
  positions?: RequestResponsePositionItem[];
}

export interface ApplicationMaterialItem {
  id: number;
  family_id: number;
  family?: FamilyRef | null;
  family_title?: string;
  family_label?: string;
  version_id?: number | null;
  version_number?: number | null;
  role: MaterialRole | string;
  role_label?: string;
  filed_or_served: MaterialFilingStatus | string;
  filed_or_served_label?: string;
  notes?: string;
}

export interface HearingOccurrenceItem {
  id: number;
  sequence_number?: number;
  occurrence_number?: number;
  status: HearingStatus | string;
  status_label?: string;
  scheduled_for?: string | null;
  scheduled_occurrence?: string;
  duration_minutes?: number | null;
  location?: string;
  judicial_officer?: string;
  binder_edition_id?: number | null;
  what_happened?: string;
  directions?: string;
}

export interface OrderTermItem {
  id: number;
  determination_id?: number;
  request_id?: number | null;
  term_number?: number | string | null;
  kind?: OrderTermKind | string;
  kind_label?: string;
  exact_text: string;
  party_bound_id?: number | null;
  party_bound?: PartyRef | null;
  party_bound_name?: string | null;
  due_date?: string | null;
  trigger_event?: string;
  status: OrderTermStatus | string;
  status_label?: string;
  linked_task_id?: number | null;
  linked_task_status?: string | null;
  compliance_family_id?: number | null;
  compliance_family_title?: string | null;
  notes?: string;
  /** Where the court said it, and what it covers. */
  source_version_id?: number | null;
  source_document?: string | null;
  source_family_id?: number | null;
  source_page?: number | null;
  source_paragraph?: string;
  scope?: string;
  pinpoint?: string;
  /** What is still needed before the proof map can show it as decided by the court. */
  pinpoint_missing?: string | null;
}

export interface OrderDocument {
  version_id: number;
  family_id: number;
  /** The file to read; null for a paper-only document. */
  reader: { label: string; version: number } | null;
  label: string;
  type: string;
  date: string | null;
}

export interface DeterminationItem {
  id: number;
  hearing_id?: number | null;
  pronounced_on?: string | null;
  entered_on?: string | null;
  reasons_released_on?: string | null;
  judicial_officer?: string;
  source_quality: SourceQuality | string;
  source_quality_label?: string;
  order_family_id?: number | null;
  order_family_title?: string | null;
  order_family?: FamilyRef | null;
  costs_treatment?: string;
  summary?: string;
  terms?: OrderTermItem[];
}

export interface ApplicationSummary {
  id: number;
  title: string;
  route: ApplicationRoute | string;
  route_label?: string;
  rule_profile_date?: string | null;
  status: ApplicationStatus | string;
  status_label?: string;
  brought_by_other_side?: boolean;
  applicant_id?: number | null;
  applicant?: PartyRef | null;
  applicant_name?: string | null;
  respondents?: PartyRef[];
  respondent_ids?: number[];
  /** Who the application is against as chosen (groups or parties), with every party that covers. */
  respondent_side?: ClaimSide;
  request_count?: number;
  hearing_count?: number;
  material_count?: number;
  determination_count?: number;
  next_hearing_date?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface ApplicationDetail extends ApplicationSummary {
  notes?: string;
  notice_family_id?: number | null;
  notice_family?: FamilyRef | null;
  hearing_notice_family_id?: number | null;
  hearing_notice_family?: FamilyRef | null;
  requests: ApplicationRequestItem[];
  materials: ApplicationMaterialItem[];
  hearings: HearingOccurrenceItem[];
  determinations: DeterminationItem[];
}

export interface CreateApplicationPayload {
  title: string;
  route: string;
  rule_profile_date?: string | null;
  applicant_id?: number | null;
  respondent_ids?: number[];
  respondent_group_ids?: number[];
  brought_by_other_side?: boolean;
  notes?: string;
}

export interface UpdateApplicationPayload {
  title?: string;
  route?: string;
  rule_profile_date?: string | null;
  status?: string;
  notes?: string;
  notice_family_id?: number | null;
  hearing_notice_family_id?: number | null;
  applicant_id?: number | null;
  respondent_ids?: number[];
  respondent_group_ids?: number[];
}

export interface CreateRequestPayload {
  summary: string;
  exact_text?: string;
  factual_basis?: string;
  legal_basis?: string;
  draft_order_terms?: string;
  speaking_notes?: string;
  claim_id?: number | null;
}

export interface UpsertPositionPayload {
  respondent_id: number;
  stance: string;
  source_version_id?: number | null;
  passage_ref?: string;
  notes?: string;
}

export interface AttachMaterialPayload {
  family_id: number;
  version_id?: number | null;
  role: string;
  filed_or_served: string;
  notes?: string;
}

export interface HearingPayload {
  status?: string;
  scheduled_for?: string | null;
  duration_minutes?: number | null;
  location?: string;
  judicial_officer?: string;
  binder_edition_id?: number | null;
  what_happened?: string;
  directions?: string;
}

export interface CreateDeterminationPayload {
  hearing_id?: number | null;
  pronounced_on?: string | null;
  entered_on?: string | null;
  reasons_released_on?: string | null;
  judicial_officer?: string;
  source_quality?: string;
  order_family_id?: number | null;
  costs_treatment?: string;
  summary?: string;
  request_dispositions?: { request_id: number; disposition: string }[];
  terms?: ({
    request_id?: number | null;
    term_number?: number;
    kind?: string;
    exact_text: string;
    party_bound_id?: number | null;
    due_date?: string | null;
    trigger_event?: string;
    summary?: string;
    due_basis?: string;
    due_counted_from?: string | null;
    due_basis_note?: string;
    notes?: string;
  } & Partial<PinpointBody>)[];
}

export interface UpdateOrderTermPayload extends Partial<PinpointBody>, Partial<Omit<RequirementBody, "changes" | "make_task">> {
  done_on?: string | null;
  changed_by_id?: number | null;
  status?: string;
  compliance_family_id?: number | null;
  notes?: string;
  due_date?: string | null;
}
