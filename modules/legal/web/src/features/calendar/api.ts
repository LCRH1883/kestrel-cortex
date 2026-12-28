import { api, apiUrl } from "@caseorg/api-client/api";

export type CourtDateKind =
  | "trial"
  | "pre_trial"
  | "case_planning"
  | "judicial_conference"
  | "settlement"
  | "appearance"
  | "deadline"
  | "other";

export type CourtDateStatus = "tentative" | "scheduled" | "adjourned" | "completed" | "cancelled";

/** Where a date comes from (court_calendar/due.py); "" when nobody has said. */
export type ReplyBasis = "" | "court" | "document" | "agreed" | "worked_out";

export interface CourtDateItem {
  id: number;
  proceeding_code: string;
  kind: CourtDateKind;
  kind_label: string;
  title: string;
  status: CourtDateStatus;
  status_label: string;
  start_at: string;
  end_at: string | null;
  start_occurrence?: string;
  end_occurrence?: string;
  all_day: boolean;
  timezone: string;
  location: string;
  judicial_officer: string;
  reminder_minutes: number | null;
  court_notes: string;
  /** The letter, email or attachment the date was taken from (Send to → Calendar date). */
  source_label?: string;
  /** A reply date: the court document to reply to. Null too when this case may not see the document. */
  reply_to: { id: number; label: string } | null;
  reply_party: { id: number; name: string; side: string } | null;
  basis: ReplyBasis;
  /** The order, page, letter or rule. */
  basis_note: string;
  /** What a worked-out date was counted from: the day, and the recorded step it comes from. */
  counted_from: string | null;
  counted_event: { id: number; label: string } | null;
  /** That step now has another day. The date itself is never changed. */
  counted_changed: boolean;
  created_by: string;
  created_at: string;
}

/** The next thing ahead in court: a court date, a hearing set on an application, or a term of an order. */
export interface CourtAheadItem {
  source: "court_date" | "hearing" | "order_term";
  id: number;
  title: string;
  kind_label: string;
  start_at: string;
  all_day: boolean;
  timezone: string;
  status: string;
  status_label: string;
  location: string;
  /** The application the hearing or order belongs to. */
  application_id: number | null;
  /** Where the date comes from: a ReplyBasis, or "none"; "" when nobody has said. */
  basis: string;
  reply_to: { id: number; label: string } | null;
}

export interface CourtAhead {
  next_court: CourtAheadItem | null;
  next_deadline: CourtAheadItem | null;
}

export interface CalendarAccountItem {
  id: number;
  name: string;
  kind: "microsoft_graph" | "caldav";
  kind_label: string;
  caldav_url: string;
  username: string;
  secret_env_var: string;
  secret_configured: boolean;
  shared_mailbox: string;
  calendar_id: string;
  calendar_name: string;
  include_court_dates: boolean;
  include_hearings: boolean;
  include_order_deadlines: boolean;
  is_active: boolean;
  last_synced_at: string | null;
  last_error: string;
  synced_count: number;
}

export interface ExternalCalendarOption {
  id: string;
  name: string;
  can_edit: boolean;
  is_default: boolean;
  owner: string;
}

export interface ProceedingCalendarTargetItem {
  id: number;
  account_id: number;
  account_name: string;
  calendar_id: string;
  calendar_name: string;
  enabled: boolean;
}

export interface CalendarPreviewEvent {
  source_kind: "court_date" | "hearing" | "order_deadline";
  source_id: number;
  uid: string;
  proceeding_code: string;
  summary: string;
  start_at: string;
  end_at: string;
  all_day: boolean;
  timezone: string;
  location: string;
  description: string;
  status: string;
  categories: string[];
  reminder_minutes: number | null;
  sync_state: "new" | "needs_update" | "synced";
}

export interface CalendarPreviewResponse {
  proceeding_code: string;
  calendar_id: string;
  calendar_name: string;
  is_proceeding_override: boolean;
  events: CalendarPreviewEvent[];
}

export interface CalendarSyncResponse {
  account_id: number;
  proceeding_code: string;
  calendar_id: string;
  calendar_name: string;
  is_proceeding_override: boolean;
  dry_run: boolean;
  created: { source_kind: string; source_id: number; summary: string }[];
  updated: { source_kind: string; source_id: number; summary: string }[];
  unchanged: { source_kind: string; source_id: number; summary: string }[];
  removed: { source_kind: string; source_id: number }[];
  errors: { source_kind: string; source_id: number; error: string }[];
}

export const COURT_DATE_KIND_OPTIONS: { value: CourtDateKind; label: string }[] = [
  { value: "trial", label: "Trial" },
  { value: "pre_trial", label: "Pre-trial / Trial Management Conference" },
  { value: "case_planning", label: "Case Planning Conference" },
  { value: "judicial_conference", label: "Judicial Case Conference" },
  { value: "settlement", label: "Settlement / Mediation Conference" },
  { value: "appearance", label: "Court Appearance / Mention" },
  { value: "deadline", label: "Court / Filing Deadline" },
  { value: "other", label: "Other Court Date" },
];

export const COURT_DATE_STATUS_OPTIONS: { value: CourtDateStatus; label: string }[] = [
  { value: "scheduled", label: "Scheduled" },
  { value: "tentative", label: "Tentative" },
  { value: "adjourned", label: "Adjourned" },
  { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
];

export const listCalendarAccounts = () =>
  api<{ accounts: CalendarAccountItem[] }>("calendar/accounts");

export const createCalendarAccount = (body: Record<string, unknown>) =>
  api<CalendarAccountItem>("calendar/accounts", { method: "POST", body: JSON.stringify(body) });

export const updateCalendarAccount = (id: number, body: Record<string, unknown>) =>
  api<CalendarAccountItem>(`calendar/accounts/${id}`, { method: "PATCH", body: JSON.stringify(body) });

export const deleteCalendarAccount = (id: number) =>
  api<void>(`calendar/accounts/${id}`, { method: "DELETE" });

export const listAccountCalendars = (id: number, sharedMailbox?: string) => {
  const q = sharedMailbox ? `?shared_mailbox=${encodeURIComponent(sharedMailbox)}` : "";
  return api<{ account_id: number; calendars: ExternalCalendarOption[] }>(
    `calendar/accounts/${id}/calendars${q}`,
  );
};

export const testCalendarAccount = (id: number, sharedMailbox?: string) =>
  api<{
    ok: boolean;
    account_id: number;
    calendar_count: number;
    editable_count: number;
    calendars: ExternalCalendarOption[];
  }>(`calendar/accounts/${id}/test`, {
    method: "POST",
    body: JSON.stringify(sharedMailbox ? { shared_mailbox: sharedMailbox } : {}),
  });

export const syncAllCalendarAccount = (id: number, dryRun = false) =>
  api<{
    account_id: number;
    dry_run: boolean;
    cases_synced: number;
    cases_skipped: string[];
    created: number;
    updated: number;
    unchanged: number;
    removed: number;
    errors: number;
  }>(`calendar/accounts/${id}/sync-all`, {
    method: "POST",
    body: JSON.stringify({ dry_run: dryRun }),
  });

export const listCourtDates = (code: string) =>
  api<{ court_dates: CourtDateItem[] }>(`proceedings/${encodeURIComponent(code)}/court-dates`);

export const getCourtAhead = (code: string) =>
  api<CourtAhead>(`proceedings/${encodeURIComponent(code)}/court-ahead`);

export const createCourtDate = (code: string, body: Record<string, unknown>) =>
  api<CourtDateItem>(`proceedings/${encodeURIComponent(code)}/court-dates`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const updateCourtDate = (code: string, id: number, body: Record<string, unknown>) =>
  api<CourtDateItem>(`proceedings/${encodeURIComponent(code)}/court-dates/${id}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

export const deleteCourtDate = (code: string, id: number) =>
  api<void>(`proceedings/${encodeURIComponent(code)}/court-dates/${id}`, { method: "DELETE" });

export const getProceedingCalendarTargets = (code: string) =>
  api<{ targets: ProceedingCalendarTargetItem[] }>(
    `proceedings/${encodeURIComponent(code)}/calendar/target`,
  );

export const setProceedingCalendarTarget = (
  code: string,
  body: { account_id: number; calendar_id: string; calendar_name: string; enabled?: boolean },
) =>
  api<ProceedingCalendarTargetItem>(`proceedings/${encodeURIComponent(code)}/calendar/target`, {
    method: "PUT",
    body: JSON.stringify(body),
  });

export const clearProceedingCalendarTarget = (code: string, accountId: number) =>
  api<void>(
    `proceedings/${encodeURIComponent(code)}/calendar/target?account_id=${encodeURIComponent(String(accountId))}`,
    { method: "DELETE" },
  );

export const previewProceedingCalendar = (code: string, accountId?: number) => {
  const q = accountId ? `?account_id=${accountId}` : "";
  return api<CalendarPreviewResponse>(
    `proceedings/${encodeURIComponent(code)}/calendar/preview${q}`,
  );
};

export const syncProceedingCalendar = (
  code: string,
  body: { account_id: number; calendar_id?: string; dry_run?: boolean },
) =>
  api<CalendarSyncResponse>(`proceedings/${encodeURIComponent(code)}/calendar/sync`, {
    method: "POST",
    body: JSON.stringify(body),
  });

export const icsExportUrl = (code: string) =>
  apiUrl(`proceedings/${encodeURIComponent(code)}/calendar/export.ics`);

export const allCasesIcsExportUrl = () => apiUrl("calendar/export.ics");
