/**
 * What an AI suggestion would add, in plain words (Inbox → AI suggestions). A field that only names a record for the
 * app (an id) says nothing to a person: it is never listed or edited. Pure, so it can be tested with node --test.
 */
const LABELS: Record<string, string> = {
  date_start: "Date", due_date: "Due date", worked_out: "How it was counted", from: "From", local_id: "Number",
  claim_local_id: "Claim", claim_type: "Type", kind: "Type", tag_name: "Tag", topic_tags: "Topics", party_name: "Party",
  stance: "Answer", role: "Direction", body: "Text", content: "Text", label: "Item", what_would_help: "What would help",
  draft_title: "Draft", why: "Why they matter", due_basis: "Where the date is from", starts: "What starts the time",
};
/** Shown even when empty, because an empty one is worth knowing. */
const WHEN_EMPTY: Record<string, string> = { date_start: "No date", due_date: "No date" };
/** Fields with a fixed set of values, and the values whose words are not simply their name. */
const CHOICES: Record<string, Record<string, string>> = {
  kind: { pre_trial: "Pre-trial" }, status: { agreed: "Agreed / admitted" }, role: {}, priority: {}, category: {}, strength: {}, claim_type: {},
  side: { ours: "Our side" }, due_basis: { court: "Written in the document", worked_out: "Worked out by a person", none: "No date is given" },
  stance: { partly: "Admits in part", no_knowledge: "Outside knowledge" },
};
const NUMBER_OF_A_CLAIM = new Set(["local_id", "claim_local_id"]);

const sentence = (key: string) => {
  const words = key.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

/** "date_start" → "Date"; a field without words of its own is spelled out ("some_field" → "Some field"). */
export const fieldLabel = (key: string) => LABELS[key] ?? sentence(key);

/** "anchor_uuid", "party_id", "anchor_ids": for the app only. A claim's number ("A12") is not. What the AI was not
 * given ("left_out") has its own note. */
export const isIdField = (key: string) => key === "left_out" || key === "left_out_text" || key === "not_read" || !NUMBER_OF_A_CLAIM.has(key) && /(^|_)(id|ids|uuid|uuids)$/.test(key);

/** A value as text; dates are given as written ("2024-01-15") for the screen to format. */
export function fieldText(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length)) return WHEN_EMPTY[key] ?? "";
  if (typeof value === "string") return CHOICES[key] && /^[a-z_]+$/.test(value) ? CHOICES[key][value] ?? sentence(value) : value;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map((v) => fieldText("", v)).filter(Boolean).join(", ");
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** The rows of "What accepting adds": without ids, empty fields and what the heading already says. */
export function addedRows(payload: Record<string, unknown> | null | undefined, title: string): { key: string; label: string; text: string }[] {
  const linked = payload?.link_basis;
  return Object.entries(payload ?? {})
    .filter(([key, v]) => !isIdField(key) && !(linked && ["link_basis", "claim_local_ids"].includes(key)) && !(key === "title" && v === title))
    .map(([key, v]) => ({ key, label: fieldLabel(key), text: fieldText(key, v) }))
    .filter((row) => row.text);
}
