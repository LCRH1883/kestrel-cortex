/** Types and wording for the files of a chat export. No React here, so it runs under `node --test`. */

export type MediaKind = "photo" | "audio" | "video" | "other";
export type LinkMatch = "exact_name" | "numbering";
export type LinkStatus = "suggested" | "confirmed" | "rejected";

export interface MediaFlag {
  code: string;
  label: string;
}

export interface MediaLink {
  id: number;
  /** The message's number in the reading shown. */
  seq: number;
  match: LinkMatch;
  match_label: string;
  status: LinkStatus;
  status_label: string;
}

export interface MediaFile {
  id: number;
  name: string;
  path: string;
  size: number;
  kind: MediaKind;
  kind_label: string;
  media_type: string;
  sha256: string;
  /** Null while the file is part of the chat. `here` false: an item of its own that this case can't see. */
  added: { here: boolean; label: string | null; title: string | null } | null;
  /** Its own flags once it is an item of this case; the chat's until then. Null when not read for this list. */
  flags: MediaFlag[] | null;
  /** Sent by a message marked not for court, and not yet an evidence item of its own. */
  not_for_court?: boolean;
  links: MediaLink[];
  matched: boolean;
}

export interface ChatMediaIndex {
  status: "none" | "pending" | "running" | "done" | "refused" | "failed";
  status_label: string;
  detail: string;
  entries: number;
  skipped: { path: string; reason: string }[];
  finished_at: string | null;
}

export interface MissingName {
  seq: number;
  name: string;
  code: string;
  text: string;
}

export interface ChatMedia {
  index: ChatMediaIndex;
  part_of: { label: string; title: string };
  chat_flags: MediaFlag[];
  files: MediaFile[];
  unmatched: number[];
  missing: MissingName[];
  generation: number | null;
}

export interface MessageMedia {
  file: MediaFile;
  link: MediaLink;
}

export interface MessageMediaEntry {
  files: MessageMedia[];
  /** Names the message gives whose file is not in the export. */
  missing: MissingName[];
}

export type MessageMediaMap = Map<number, MessageMediaEntry>;

/** Files and missing names per message number. A rejected suggestion is not shown under its message. */
export function groupBySeq(media: ChatMedia | undefined): MessageMediaMap {
  const out: MessageMediaMap = new Map();
  if (!media) return out;
  const entry = (seq: number) => {
    let e = out.get(seq);
    if (!e) out.set(seq, (e = { files: [], missing: [] }));
    return e;
  };
  for (const file of media.files)
    for (const link of file.links) if (link.status !== "rejected") entry(link.seq).files.push({ file, link });
  for (const m of media.missing) entry(m.seq).missing.push(m);
  for (const e of out.values()) e.files.sort((a, b) => a.file.name.localeCompare(b.file.name));
  return out;
}

/** Where the file lives as evidence, in words: part of the chat, or an item of its own. */
export function whereWords(file: Pick<MediaFile, "name" | "added">, partOf: { label: string }): string {
  if (file.added?.here && file.added.label) return `${file.added.label} (its own evidence item), file ${file.name}`;
  if (file.added) return `part of ${partOf.label} (chat), file ${file.name} · added as evidence in another case`;
  return `part of ${partOf.label} (chat), file ${file.name}`;
}

/** How the file was tied to the message, when that needs saying. */
export function linkWords(link: Pick<MediaLink, "match" | "status">): string | null {
  if (link.match !== "numbering") return null;
  return link.status === "confirmed"
    ? "Matched by the app's file numbering and the date · confirmed by you"
    : "Suggested by the app's file numbering and the date · not confirmed";
}

export const canAdd = (file: Pick<MediaFile, "added">) => file.added == null;

export function sizeWords(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
