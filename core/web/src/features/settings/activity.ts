/** Words and query strings for Settings › Activity log. Pure functions, so they can be tested with node --test. */

export type ActivityRow = {
  id: number;
  at: string;
  action: string;
  action_label: string;
  person: string | null;
  case: string | null;
  target_type: string | null;
  target_id: string | null;
  target_label: string | null;
  detail: Record<string, unknown>;
  ip: string | null;
  user_agent: string | null;
};

export type ActivityPage = { count: number; page: number; pages: number; page_size: number; results: ActivityRow[] };

export type Choice = { value: string; label: string };
export type ActivityFilterChoices = { areas: Choice[]; actions: Choice[]; people: string[]; cases: string[] };

export type ActivityFilters = { case?: string; action?: string; person?: string; from?: string; to?: string };

/** `settings/activity?…` for these filters and this page. Empty filters are left out. */
export function activityPath(filters: ActivityFilters, page = 1, pageSize = 50): string {
  const q = new URLSearchParams();
  for (const key of ["case", "action", "person", "from", "to"] as const) {
    const value = filters[key]?.trim();
    if (value) q.set(key, value);
  }
  if (page > 1) q.set("page", String(page));
  if (pageSize !== 50) q.set("page_size", String(pageSize));
  const s = q.toString();
  return s ? `settings/activity?${s}` : "settings/activity";
}

/** "Who": the person, or the plain reason there is none. */
export function personWords(row: Pick<ActivityRow, "person" | "action">): string {
  if (row.action === "auth.sign_in_failed" || row.action === "auth.sign_in_wait")
    return row.person ? `Someone, as “${row.person}”` : "Someone";
  return row.person ?? "The app";
}

/** "What": the thing acted on, e.g. "EV-0042" or "Backups". */
export function targetWords(row: Pick<ActivityRow, "target_label" | "target_type" | "target_id">): string {
  if (row.target_label) return row.target_label;
  if (row.target_type && row.target_id) return `${row.target_type} ${row.target_id}`;
  return "";
}

const DETAIL_WORDS: Record<string, (v: unknown) => string | null> = {
  hosted: (v) =>
    v === true ? "sent to a hosted AI (outside this computer)" : v === false ? "local AI (on this computer)" : null,
  profile: (v) => (v ? `AI: ${v}` : null),
  from: (v) => (v ? `from ${v}` : null),
  to: (v) => (v ? `to ${v}` : null),
  audience: (v) => (v ? `audience: ${v}` : null),
  category: (v) => (v ? `${v}` : null),
  filename: (v) => (v ? `file: ${v}` : null),
  kind: (v) => (v ? `${v}` : null),
  change: (v) => (v ? String(v).replace(/_/g, " ") : null),
  fields: (v) => (Array.isArray(v) && v.length ? `changed: ${v.join(", ").replace(/_/g, " ")}` : null),
  trigger: (v) => (v ? `${v}` : null),
  error: (v) => (v ? `problem: ${v}` : null),
  to_version: (v) => (v ? `version ${v}` : null),
  status: (v) => (v ? `${v}` : null),
  languages: (v) => (Array.isArray(v) ? v.join(", ") : v ? String(v) : null),
  from_message: (v) => (v != null ? `messages ${v}` : null),
  to_message: (v) => (v != null ? `to ${v}` : null),
};

/** A short line of the details worth reading; ids and hashes stay in the full record. */
export function detailWords(detail: Record<string, unknown>): string {
  const parts: string[] = [];
  for (const [key, words] of Object.entries(DETAIL_WORDS)) {
    if (!(key in detail)) continue;
    const text = words(detail[key]);
    if (text) parts.push(text);
  }
  return parts.join(" · ");
}
