// `@` mentions in an event's wording. Generic over what can be mentioned: each option has a `kind`
// (person, organization, or thing for a place or thing of the case), so one picker serves them all.

export interface MentionOption {
  kind: string;
  id: number;
  name: string;
  short_name?: string;
  /** For a place or thing: place, object, document_not_held or other (its shape). */
  thing_kind?: string;
}

const isPerson = (o: MentionOption) => o.kind === "person" || o.kind === "organization";

export type Segment = { text: string } | { text: string; mention: MentionOption };

export const mentionKey = (o: Pick<MentionOption, "kind" | "id">) => `${o.kind}:${o.id}`;

const WORD = /[\p{L}\p{N}_]/u;

/** Options whose name or short name starts a word matching the query; case and accents ignored. */
export function matchesQuery(o: MentionOption, query: string): boolean {
  const q = fold(query.trim());
  const starts = (s?: string) => !!s && fold(s).split(/\s+/).some((_, i, all) => all.slice(i).join(" ").startsWith(q));
  return !q || starts(o.name) || starts(o.short_name);
}

function fold(s: string) {
  return s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/** Split wording into plain text and `@Name` mentions of known options (longest name wins). */
export function parseMentions(text: string, options: MentionOption[]): Segment[] {
  const forms = options
    .flatMap((o) => [o.name, o.short_name].filter((n): n is string => !!n && n.trim().length > 0).map((n) => ({ n, o })))
    .sort((a, b) => b.n.length - a.n.length);
  const out: Segment[] = [];
  let plain = "";
  let i = 0;
  while (i < text.length) {
    if (text[i] === "@" && (i === 0 || !WORD.test(text[i - 1]))) {
      const hit = forms.find(({ n }) => {
        const end = i + 1 + n.length;
        return fold(text.slice(i + 1, end)) === fold(n) && (end >= text.length || !WORD.test(text[end]));
      });
      if (hit) {
        if (plain) out.push({ text: plain });
        plain = "";
        const written = text.slice(i + 1, i + 1 + hit.n.length);
        out.push({ text: written, mention: hit.o });
        i += 1 + hit.n.length;
        continue;
      }
    }
    plain += text[i];
    i += 1;
  }
  if (plain) out.push({ text: plain });
  return out;
}

/** The wording as saved: mentions keep their name and lose the @. */
export function plainWording(text: string, options: MentionOption[]): string {
  return parseMentions(text, options).map((s) => s.text).join("");
}

/** Each option mentioned in the wording, once, in order of first mention. */
export function mentioned(text: string, options: MentionOption[]): MentionOption[] {
  const seen = new Map<string, MentionOption>();
  for (const s of parseMentions(text, options)) if ("mention" in s) seen.set(mentionKey(s.mention), s.mention);
  return [...seen.values()];
}

/** A name found in the text that could be linked: who or what it may be, unless already linked or set aside. */
export interface FoundCandidate {
  party_id?: number;
  thing_id?: number;
  name: string;
}

export interface FoundName {
  written: string;
  candidates: FoundCandidate[];
}

/** The mention key a found candidate would link: thing:<id> for a place or thing, person:<id> otherwise. */
export const candidateKey = (c: FoundCandidate) => (c.thing_id != null ? `thing:${c.thing_id}` : `person:${c.party_id}`);
const linkedKey = (o: MentionOption) => (isPerson(o) ? `person:${o.id}` : mentionKey(o));

export function linkSuggestions(found: FoundName[], linked: MentionOption[], ignored: string[]): FoundName[] {
  const keys = new Set(linked.map(linkedKey));
  const seen = new Set<string>();
  return found.filter((f) => {
    const key = fold(f.written);
    if (seen.has(key) || ignored.includes(key)) return false;
    seen.add(key);
    return !f.candidates.some((c) => keys.has(candidateKey(c)));
  });
}

/** The option a found candidate stands for, from the picker's options. */
export function candidateOption(c: FoundCandidate, options: MentionOption[]): MentionOption | undefined {
  return options.find((o) => linkedKey(o) === candidateKey(c));
}

/** What the save sends: people as roles, places and things as "mentioned" links. */
export const linkedPeople = (linked: MentionOption[]) => linked.filter(isPerson).map((o) => ({ party_id: o.id }));
export const linkedThings = (linked: MentionOption[]) =>
  linked.filter((o) => o.kind === "thing").map((o) => ({ thing_id: o.id }));

export const ignoreKey = (written: string) => fold(written);
