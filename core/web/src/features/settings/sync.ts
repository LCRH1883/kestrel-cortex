/** Types and plain-language words for Settings › Sync and the top-bar sync indicator.
 *  Pure functions, so they can be tested with node --test. API calls live in syncApi.ts. */
import type { SyncPause, SyncWaiting } from "./syncPause.ts";

export type PeerStatus =
  | "idle"
  | "syncing"
  | "synced"
  | "offline"
  | "paused_update_desktop"
  | "paused_update_server"
  | "paused_protocol"
  | "error"
  | "revoked"
  | "server_restored";

export type FileMode = "all" | "on_demand";

export interface SyncPeer {
  server_url: string;
  hub_name: string;
  hub_replica_uuid: string;
  token_prefix: string;
  status: PeerStatus;
  status_label: string;
  status_detail: string;
  /** Set while a person has paused sync (absent from an older server). */
  pause?: SyncPause | null;
  last_cursor: number;
  last_pushed_cursor?: number;
  last_synced_at: string | null;
  paired_at: string;
  file_mode: FileMode;
  sync_all_cases: boolean;
  selected_proceeding_uuids: string[];
}

export interface SyncStatus {
  edition: string;
  replica: { uuid: string; name: string; role: "hub" | "spoke" };
  peer: SyncPeer | null;
  waiting?: SyncWaiting | null;
}

export interface SyncDevice {
  id: number;
  name: string;
  replica_uuid: string;
  user: string;
  token_prefix: string;
  last_cursor: number;
  last_seen_at: string | null;
  created_at: string;
  revoked_at: string | null;
  active: boolean;
}

export interface PendingCode {
  id: number;
  code_prefix: string;
  device_name: string;
  expires_at: string;
}

export interface DevicesOverview {
  shared_site?: boolean;
  devices: SyncDevice[];
  pairing_codes: PendingCode[];
}

/** Older servers cannot report the trust boundary. Ask explicitly in that case. */
export function canCreatePairingCode(sharedSite: boolean | undefined, trusted: boolean): boolean {
  return sharedSite === false || trusted;
}

export interface NewPairingCode {
  id: number;
  code: string;
  code_prefix: string;
  expires_at: string;
}

export interface SyncCase {
  uuid: string;
  code: string;
  name: string;
  keep_local_only: boolean;
  allow_privileged_sync: boolean;
}

/** A desktop's pushed edit that met a server edit (as the server reports it to the desktop). */
export interface PushConflict {
  id: number;
  model: string;
  uuid: string;
  op: "U" | "D";
  changed_fields: string[];
}

/** The result of "Sync now": changes sent (pushed) first, then changes received (pulled). */
export interface PullResult {
  status: PeerStatus | "unpaired" | "paused";
  detail?: string;
  /** Another sync (the background one, or Sync now) was already running. */
  busy?: boolean;
  applied?: number;
  skipped?: number;
  blobs?: number;
  integrity_alarms?: unknown[];
  errors?: unknown[];
  pushed?: number;
  push_skipped?: number;
  blobs_uploaded?: number;
  conflicts?: PushConflict[];
  push_integrity_alarms?: unknown[];
  push_errors?: unknown[];
}

/** What happened, as the server reports it; the words for each kind are in syncConflictCopy.ts. */
export type ConflictKind =
  | "edited_both"
  | "deleted_on_server"
  | "deleted_on_desktop"
  | "missing_target"
  | "deferred_delete"
  | "linked_review"
  | "duplicate_link"
  | "waiting_link"
  | "waiting_parent";

/** Where a record lives, for a link (null when hidden or unknown). */
export interface ConflictPlace {
  case_code: string | null;
  evidence_label: string | null;
}

/** Work on this computer that still uses a record the server deleted. */
export interface BlockingWork extends ConflictPlace {
  record: string;
}

/** A record a desktop's change refers to: back on the server, deleted, held in another conflict, or unknown. */
export interface ConflictTarget {
  field: string;
  record: string;
  state: "present" | "deleted" | "held" | "missing";
  conflict_id: number | null;
}

export interface ConflictOption {
  key: "keep_server" | "apply_desktop" | "merge" | "keep_both";
  allowed: boolean;
  reason: string;
  /** What to send for it; null when it is not possible. */
  choice: ConflictChoice | null;
}

/** One detail of a record in both versions, in words ("" = nothing entered). Its fields always move together. */
export interface MergeDetail {
  key: string;
  label: string;
  server: string;
  desktop: string;
}

/** A conflict waiting for staff to choose a version (Settings › Sync). */
export interface SyncConflict extends Partial<ConflictPlace> {
  id: number;
  kind?: ConflictKind;
  blocking?: BlockingWork[];
  targets?: ConflictTarget[];
  can_keep_server?: boolean;
  can_apply_desktop?: boolean;
  /** Every way out, and why the ones that are not possible are not (absent from an older server). */
  choices?: ConflictOption[];
  /** Names the two copies as shown; sent back with a choice so one made on an older copy is refused. */
  shown_token?: string | null;
  /** The details that differ and can be picked one by one; empty when the record cannot be merged. */
  merge_details?: MergeDetail[];
  /** The server's row is gone by now. */
  server_gone?: boolean;
  model: string;
  model_name: string;
  table: string;
  row_uuid: string;
  proceeding_uuid: string | null;
  device: string | null;
  op: "U" | "D";
  changed_fields: string[];
  /** For "waiting_parent": the plain name of the record it waits for (e.g. "production edition"). */
  waiting_for?: string | null;
  protected_review?: boolean;
  linked_review?: LinkedReview | null;
  linked_review_required?: boolean;
  withheld?: boolean;
  server_fields: Record<string, unknown>;
  desktop_fields: Record<string, unknown>;
  status: "pending" | ConflictChoice;
  created_at: string;
  resolved_at: string | null;
  resolved_by: string | null;
}

/** One of two separately created links at the same passage. */
export interface DuplicateLink {
  uuid: string;
  direction: string;
  note: string;
  author: string | null;
  created_at: string;
  reviewed: boolean;
  citations: number;
}

export interface LinkedReview {
  ids: number[];
  token: string;
  label: string;
  server: string;
  desktop: string;
  /** "duplicate_link": two links a person may merge ("apply_desktop") or keep apart ("keep_server").
   *  "waiting_link": this computer keeps a link aside until the server decides about its pair (no choice here). */
  kind?: "duplicate_link" | "waiting_link";
  case_code?: string;
  evidence_label?: string;
  page?: number | null;
  target?: string;
  target_path?: string;
  links?: DuplicateLink[];
  merge_problem?: string | null;
}

export function visibleConflictRows(conflicts: SyncConflict[]) {
  const byId = new Map(conflicts.map((conflict) => [conflict.id, conflict]));
  const linkedByPrimary = new Map<number, LinkedReview>();
  const grouped = new Set<number>();

  for (const conflict of conflicts) {
    const linked = conflict.linked_review;
    if (conflict.withheld || !linked || linked.ids[0] !== conflict.id) continue;
    if (!linked.ids.every((id) => {
      const member = byId.get(id);
      return member && !member.withheld;
    })) continue;
    linkedByPrimary.set(conflict.id, linked);
    for (const id of linked.ids.slice(1)) grouped.add(id);
  }

  return conflicts
    .filter((conflict) => !grouped.has(conflict.id))
    .map((conflict) => ({ conflict, review: linkedByPrimary.get(conflict.id) }));
}

export type ConflictChoice = "keep_server" | "apply_desktop" | "merge" | "keep_both";

/** Which copy each differing detail is taken from, by MergeDetail.key. */
export type MergePicks = Record<string, "server" | "desktop">;

export type Tone = "ok" | "busy" | "warning" | "error" | "neutral";

const LABELS: Record<PeerStatus, string> = {
  idle: "Not synced yet",
  syncing: "Syncing",
  synced: "Up to date",
  offline: "Waiting for the server",
  paused_update_desktop: "Paused: update this desktop app",
  paused_update_server: "Paused: the server needs updating",
  paused_protocol: "Paused: sync versions differ",
  error: "Sync stopped by an error",
  revoked: "Access removed",
  server_restored: "Stopped: the server was restored from a backup",
};

/** The badge text on Settings › Sync. */
export function statusLabel(status: PeerStatus): string {
  return LABELS[status] ?? "Unknown";
}

export function statusTone(status: PeerStatus): Tone {
  if (status === "synced") return "ok";
  if (status === "syncing") return "busy";
  if (status === "error" || status === "revoked") return "error";
  if (status === "idle") return "neutral";
  return "warning";
}

/** The short word in the top bar. */
export function pillLabel(status: PeerStatus): string {
  if (status === "synced") return "Synced";
  if (status === "syncing") return "Syncing…";
  if (status === "offline") return "Waiting for server";
  if (status === "idle") return "Not synced";
  if (status === "error" || status === "revoked" || status === "server_restored") return "Sync stopped";
  return "Sync paused";
}

/** Ant Design Tag colour for a tone (always shown with a word, never colour alone). */
export function toneColor(tone: Tone): string {
  return { ok: "success", busy: "processing", warning: "warning", error: "error", neutral: "default" }[tone];
}

export function lastSyncedLine(at: string | null, format: (iso: string) => string): string {
  return at ? `Last synced ${format(at)}` : "Not synced yet";
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** One line after "Sync now": what was sent, what was received, and anything that needs attention. */
export function pullSummary(result: PullResult): string {
  if (result.status === "unpaired") return "This computer is not connected to a server.";
  if (result.status === "paused") return result.detail || "Sync is paused.";
  if (result.busy) return result.detail || "A sync is already running. It will finish on its own.";
  if (result.status !== "synced") return result.detail || statusLabel(result.status);
  const sent = plural(result.pushed ?? 0, "change", "changes") + " sent";
  const received = plural(result.applied ?? 0, "change", "changes") + " received";
  const files = (result.blobs ?? 0) + (result.blobs_uploaded ?? 0);
  const incomplete = Boolean(result.errors?.length || result.integrity_alarms?.length ||
    result.push_errors?.length || result.push_integrity_alarms?.length);
  const heading = incomplete ? "Sync incomplete" : result.conflicts?.length ? "Review conflicts" : "Up to date";
  let line = `${heading}: ${sent}, ${received}, ${plural(files, "file", "files")} transferred.`;
  const conflicts = result.conflicts?.length ?? 0;
  if (conflicts) {
    line += ` ${plural(conflicts, "item was", "items were")} also changed on the server: the server kept its version until someone there chooses which one to keep.`;
  }
  const refused = (result.push_errors?.length ?? 0) + (result.push_integrity_alarms?.length ?? 0);
  if (refused) line += ` ${plural(refused, "change was", "changes were")} not accepted by the server; ${refused === 1 ? "it stays" : "they stay"} on this computer.`;
  const alarms = result.integrity_alarms?.length ?? 0;
  if (alarms) line += ` ${plural(alarms, "item differs", "items differ")} from the server and ${alarms === 1 ? "was" : "were"} kept as on this computer.`;
  const errors = result.errors?.length ?? 0;
  if (errors) line += ` ${plural(errors, "change", "changes")} could not be saved.`;
  return line;
}

/** "Edited on Laptop: title, status" — one line per conflict. */
export function conflictLine(
  c: Pick<SyncConflict, "op" | "device" | "changed_fields"> & { server_fields?: Record<string, unknown>; withheld?: boolean },
): string {
  if (c.withheld) return "The source is unavailable. Conflict details are hidden.";
  const who = c.device ? `on ${c.device}` : "on a desktop";
  if (c.op === "D") return `Deleted ${who}, but changed on the server`;
  if (c.server_fields && Object.keys(c.server_fields).length === 0) {
    return `Deleted on the server, but changed ${who}`;
  }
  const fields = c.changed_fields.map((f) => f.replace(/_/g, " "));
  return `Changed ${who}: ${fields.length ? fields.join(", ") : "no visible fields"}`;
}

/** A field value for showing side by side (short, plain text). */
export function fieldValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "(empty)";
  if (typeof value === "object") {
    const user = (value as { username?: unknown }).username;
    return typeof user === "string" ? user : JSON.stringify(value);
  }
  const text = String(value);
  return text.length > 120 ? `${text.slice(0, 117)}…` : text;
}

/** "abcd efgh-jk lm" → "ABCD-EFGH-JKLM" (as far as typed). */
export function formatPairingCode(raw: string): string {
  const plain = raw.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
  return plain.match(/.{1,4}/g)?.join("-") ?? "";
}

export function isPairingCodeComplete(raw: string): boolean {
  return formatPairingCode(raw).length === 14;
}

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);
const LOCAL_SUFFIXES = [".local", ".lan", ".home.arpa", ".internal"];

function isLoopbackHost(host: string): boolean {
  const h = host.toLowerCase();
  return LOOPBACK.has(h) || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(h);
}

function isPrivateLanHost(host: string): boolean {
  const h = host.toLowerCase().replace(/^\[|\]$/g, "");
  if (!h) return false;
  if (isLoopbackHost(h)) return true;
  const ipv4 = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(h);
  if (ipv4) {
    const octets = ipv4.slice(1).map(Number);
    if (octets.some((n) => n > 255)) return false;
    const [a, b] = octets;
    return (
      a === 10 ||
      (a === 172 && b >= 16 && b <= 31) ||
      (a === 192 && b === 168) ||
      (a === 100 && b >= 64 && b <= 127) ||
      (a === 169 && b === 254)
    );
  }
  if (h.includes(":")) {
    // IPv6 ULA (fc00::/7) or link-local (fe80::/10)
    return /^(fc|fd|fe[89ab])/i.test(h);
  }
  const bare = h.replace(/\.$/, "");
  return !bare.includes(".") || LOCAL_SUFFIXES.some((s) => bare.endsWith(s));
}

/** Why a server address cannot be used, or null when it can (the server checks again). */
export function serverUrlProblem(raw: string): string | null {
  const value = raw.trim();
  if (!value) return "Enter the server address.";
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return "Enter the full address, starting with https:// or http://";
  }
  if (url.protocol === "https:") return null;
  if (url.protocol === "http:" && isPrivateLanHost(url.hostname)) return null;
  if (url.protocol === "http:") {
    return "Public server addresses must start with https:// (http:// only works on your local network).";
  }
  return "Enter the full address, starting with https:// or http://";
}

/** Non-blocking warning when syncing over plain http:// on a local network. */
export function serverUrlWarning(raw: string): string | null {
  const value = raw.trim();
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol === "http:" && !isLoopbackHost(url.hostname) && isPrivateLanHost(url.hostname)) {
      return "This address uses unencrypted http:// on your local network. Only use it on a trusted private network — use https:// over the internet.";
    }
  } catch {
    return null;
  }
  return null;
}

export function casesLine(peer: Pick<SyncPeer, "sync_all_cases" | "selected_proceeding_uuids">): string {
  if (peer.sync_all_cases) return "All cases";
  const n = peer.selected_proceeding_uuids.length;
  return n ? plural(n, "case", "cases") : "No cases";
}

export function deviceLine(d: Pick<SyncDevice, "active" | "last_seen_at">, format: (iso: string) => string): string {
  if (!d.active) return "Access removed";
  return d.last_seen_at ? `Last seen ${format(d.last_seen_at)}` : "Not seen yet";
}
