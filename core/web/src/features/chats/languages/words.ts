/** Words for the language of messages: always a word ("Korean"), never a colour or a bare code. Pure, so it is tested. */

/** What the language detector found for a chat (GET …/languages). */
export interface ChatLanguages {
  /** False when the detector is not installed here: nothing is marked, filtered or left out of a translation run. */
  available: boolean;
  detector: string;
  version: string;
  /** The languages it chooses among. */
  languages: string[];
  /** Messages with text. */
  total: number;
  detected: number;
  /** Messages not looked at yet. */
  pending: number;
  counts: { language: string; count: number }[];
  /** Messages in more than one language. */
  mixed: number;
  /** Too short to tell (a word, a name, a link, numbers, emoji): never guessed. */
  unknown: number;
  /** True when the rows were made with another set of languages or another detector version. */
  stale: boolean;
}

export const MIXED = "mul";
export const UNKNOWN = "unknown";

const NAMES: Record<string, string> = { ko: "Korean", en: "English", fr: "French", ja: "Japanese", zh: "Chinese", es: "Spanish", de: "German" };

/** "ko" -> "Korean"; "fr-CA" -> "French"; a code nothing has a name for stays the code. */
export function languageName(code: string): string {
  const base = code.split("-")[0].toLowerCase();
  if (NAMES[base]) return NAMES[base];
  try {
    const name = new Intl.DisplayNames(["en"], { type: "language" }).of(base);
    return name && name !== base ? name : code;
  } catch {
    return code;
  }
}

/** The mark on a message: "Korean", or "Korean + English" for a message in both. Nothing when it is not known. */
export function languageMark(codes: string[] | undefined): string {
  return (codes ?? []).map(languageName).join(" + ");
}

/** The choices of the language filter, most messages first; only what the chat actually has. */
export function filterOptions(data: ChatLanguages | undefined): { value: string; label: string }[] {
  if (!data?.available || !data.detected) return [];
  const n = (count: number) => count.toLocaleString("en");
  return [
    { value: "", label: "Any language" },
    ...data.counts.map((c) => ({ value: c.language, label: `${languageName(c.language)} · ${n(c.count)}` })),
    ...(data.mixed ? [{ value: MIXED, label: `More than one language · ${n(data.mixed)}` }] : []),
    ...(data.unknown ? [{ value: UNKNOWN, label: `Too short to tell · ${n(data.unknown)}` }] : []),
  ];
}

/** How the filter in force reads in the bar above the messages. */
export function filterWords(code: string): string {
  if (code === MIXED) return "in more than one language";
  if (code === UNKNOWN) return "too short to tell the language";
  return `in ${languageName(code)}`;
}

/** One line under the counts: what is still open, or why there are no counts. */
export function stateWords(data: ChatLanguages): string {
  if (!data.available) return "Language detection is not installed on this installation, so messages carry no language.";
  if (data.pending) return `${data.pending.toLocaleString("en")} of ${data.total.toLocaleString("en")} messages not looked at yet.`;
  if (data.stale) return "Worked out with another set of languages; detect again to bring it up to date.";
  return `Told apart: ${data.languages.map(languageName).join(", ")}.`;
}

/**
 * How many messages a layer still has to translate: those with text, less the ones already written in the layer's
 * language (the detector's finding; an AI run does not send them), less what the layer already has.
 */
export function leftToTranslate(layer: { total: number; same_language?: number }, have: number): number {
  return Math.max(0, layer.total - (layer.same_language ?? 0) - have);
}

/** The languages the detector tells apart, as a setting (GET settings/chat-languages). */
export interface ChatLanguageSetting {
  /** False when the detector is not installed here: nothing can be chosen. */
  available: boolean;
  detector: string;
  version: string;
  /** Every language the detector can tell. */
  supported: string[];
  /** The languages chosen here; empty when nothing is chosen. */
  chosen: string[];
  is_set: boolean;
  /** The installation's own set, used when nothing is chosen. */
  default: string[];
  /** What detection chooses among now (a chat's translation languages are added for that chat). */
  in_use: string[];
  /** Chats that have been read, and how many of them carry marks made with another set. */
  chats: number;
  outdated: number;
  updated_by: string | null;
  updated_at: string | null;
}

/** "Korean, English": a list of languages in words. */
export const languageList = (codes: string[]) => codes.map(languageName).join(", ");

/** The choices of the setting: "Korean (ko)", by name. */
export function languageOptions(codes: string[]): { value: string; label: string }[] {
  return codes
    .map((code) => ({ value: code, label: `${languageName(code)} (${code})` }))
    .sort((a, b) => a.label.localeCompare(b.label, "en"));
}

/** Whether two choices are the same set of languages, whatever their order. */
export function sameLanguages(a: string[], b: string[]): boolean {
  const x = new Set(a);
  const y = new Set(b);
  return x.size === y.size && [...x].every((code) => y.has(code));
}

/** Why a choice can't be saved, or null when it can. */
export function choiceProblem(picked: string[]): string | null {
  return new Set(picked).size < 2 ? "Choose at least two languages: with one alone there is nothing to tell apart." : null;
}

/** One line: what is told apart now, and where that list comes from. */
export function inUseWords(s: Pick<ChatLanguageSetting, "in_use" | "is_set" | "updated_by">): string {
  const from = s.is_set ? `chosen here${s.updated_by ? ` by ${s.updated_by}` : ""}` : "the default of this installation";
  return `Told apart now: ${languageList(s.in_use)} (${from}).`;
}

/** One line about the chats already read: how many carry marks made with another list. */
export function outdatedWords(s: Pick<ChatLanguageSetting, "chats" | "outdated">): string {
  const chats = (n: number) => `${n.toLocaleString("en")} chat${n === 1 ? "" : "s"}`;
  if (!s.chats) return "No chat has been read yet.";
  if (!s.outdated) return `The language marks of ${s.chats === 1 ? "the one chat" : `all ${chats(s.chats)}`} read so far were made with this list.`;
  return `${s.outdated.toLocaleString("en")} of ${chats(s.chats)} ${s.outdated === 1 ? "carries" : "carry"} language marks made with another list.`;
}
