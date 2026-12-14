// The exhibit copy of chat messages (a fixed PDF saved as its own evidence item): what is asked of the server and
// the words for what came back. No imports: tested with node --test.

/** What the copy is made from: a kept excerpt, or a run of messages selected in one chat. */
export type ExhibitTarget =
  | { kind: "excerpt"; id: number; title: string; chats: ExhibitChat[] }
  | { kind: "run"; chat: ExhibitChat; generation?: number | null; from: number; to: number };

export interface ExhibitChat {
  label: string;
  version: number;
  title: string;
}

/** One reason the server refused: the chat, a file added from it, or messages in the run are not for court. */
export interface Refusal {
  code: string;
  label: string;
  detail: string;
  seqs?: number[];
}

export interface MadeExhibit {
  id: number;
  title: string;
  /** The new evidence item's label; null when this case can't see it any more. */
  label: string | null;
  version: number;
  sha256: string;
  pages: number;
  translations: boolean;
  /** How many translations of transcripts it printed (0 for a copy made before they could be printed). */
  transcript_translations?: number;
  created_at: string;
}

export const chatsOf = (t: ExhibitTarget): ExhibitChat[] => (t.kind === "excerpt" ? t.chats : [t.chat]);

/** Translations of the transcripts can be chosen only when a translation and the transcripts are both printed. */
export function transcriptTranslationsOpen(
  t: ExhibitTarget,
  translations: boolean,
  layers: Record<string, number | undefined>,
  transcripts: boolean,
): boolean {
  return translations && transcripts && chatsOf(t).some((c) => !!layers[c.label]);
}

/** The POST body. Translations are printed only when asked for, and only for the chats with a layer chosen. */
export function exhibitBody(
  t: ExhibitTarget,
  translations: boolean,
  layers: Record<string, number | undefined>,
  transcripts = false,
  transcriptTranslations = false,
) {
  const chosen: Record<string, number> = {};
  if (translations) for (const c of chatsOf(t)) if (layers[c.label]) chosen[c.label] = layers[c.label]!;
  const options = {
    translations: translations && Object.keys(chosen).length > 0,
    layers: chosen,
    ...(transcripts ? { transcripts: true } : {}),
    ...(transcriptTranslations && transcriptTranslationsOpen(t, translations, layers, transcripts)
      ? { transcript_translations: true }
      : {}),
  };
  if (t.kind === "excerpt") return { excerpt: t.id, ...options };
  return {
    label: t.chat.label,
    version: t.chat.version,
    ...(t.generation != null ? { generation: t.generation } : {}),
    from_seq: t.from,
    to_seq: t.to,
    ...options,
  };
}

/** "messages 4–9 of EV-0042" or "the excerpt “Budget morning” (2 chats)". */
export function targetWords(t: ExhibitTarget): string {
  if (t.kind === "run") return `${t.from === t.to ? `message ${t.from}` : `messages ${t.from}–${t.to}`} of ${t.chat.label}`;
  const n = t.chats.length;
  return `the excerpt${t.title ? ` “${t.title}”` : ""} (${n} ${n === 1 ? "chat" : "chats"})`;
}

/** The refusal reasons of an error body, or [] when the error is something else. */
export function refusals(data: unknown): Refusal[] {
  const list = (data as { refused?: unknown } | null | undefined)?.refused;
  if (!Array.isArray(list)) return [];
  return list.filter((r): r is Refusal => !!r && typeof r === "object" && typeof (r as Refusal).detail === "string");
}

/** One chat a copy was made from. `label` is null when this case can't see that chat any more. */
export interface ExhibitSource {
  label: string | null;
  span: string;
  version?: number;
  title?: string;
  generation?: number;
  current_generation?: number | null;
  from_seq?: number;
  to_seq?: number;
}

/** Something in a copy's sources was tagged or marked since the copy was made (worked out by the server on read). */
export interface ExhibitWarning {
  code: string;
  label: string | null;
  detail: string;
  seqs?: number[];
}

/** A copy as the lists show it: what it was made from, as links, and the warnings in force. */
export interface ExhibitRecord extends MadeExhibit {
  made_from: ExhibitSource[];
  excerpt: { id: number | null; title: string; start: string | null; end: string | null; words: string } | null;
  warnings: ExhibitWarning[];
  created_by: string | null;
}

/** For the evidence view of one item: its record when it is a copy, and the copies made from it when it is a chat. */
export interface ExhibitAbout {
  label: string;
  copy: ExhibitRecord | null;
  copies: ExhibitRecord[];
}

/** Where a source's link opens the chat: at the first message of the run, in the reading the copy printed when the
 * chat has been read again since. Null when the chat can't be opened from this case. */
export function sourceTarget(s: ExhibitSource): { label: string; v?: number; msg?: number; gen?: number } | null {
  if (!s.label) return null;
  const older = s.generation != null && s.current_generation != null && s.generation !== s.current_generation;
  return { label: s.label, v: s.version, msg: s.from_seq, ...(older ? { gen: s.generation } : {}) };
}

/** "version 1 · Ana Park · messages 2–5" (and the reading, when the chat has been read again since). */
export function sourceWords(s: ExhibitSource): string {
  if (!s.label) return `A chat that is not in this case any more, ${s.span}`;
  const older = s.generation != null && s.current_generation != null && s.generation !== s.current_generation;
  return [
    `version ${s.version}`,
    s.title,
    s.span,
    older ? `reading ${s.generation} (the chat has been read again since)` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/** The runs a copy printed from one chat, for the chat's own list of copies: "messages 2–5, message 9". */
export const spansOf = (e: Pick<ExhibitRecord, "made_from">, label: string): string =>
  e.made_from
    .filter((s) => s.label === label)
    .map((s) => s.span)
    .join(", ");
