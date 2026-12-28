/** Places and things: shapes, group names and small helpers, kept pure so they can be tested without a browser. */

export type ThingKind = "place" | "object" | "document_not_held" | "other";

export const KIND_ORDER: ThingKind[] = ["place", "object", "document_not_held", "other"];

const GLYPH: Record<ThingKind, string> = { place: "⌖", object: "▣", document_not_held: "▤", other: "◇" };
const GROUP: Record<ThingKind, string> = {
  place: "Places",
  object: "Objects",
  document_not_held: "Documents not held",
  other: "Other",
};

const NAME: Record<ThingKind, string> = {
  place: "Place",
  object: "Object",
  document_not_held: "Document not held",
  other: "Other",
};

/** One thing's kind in sentence case: "Place", "Document not held". */
export function kindName(kind: string): string {
  return NAME[kind as ThingKind] ?? NAME.other;
}

/** "Lee's balcony (unit 4B) · Place": an option in the merge picker. */
export function mergeOptionLabel(thing: { kind: string; name: string }): string {
  return `${thing.name} · ${kindName(thing.kind)}`;
}

/** The shape shown beside a thing's name; never colour alone. */
export function kindGlyph(kind: string): string {
  return GLYPH[kind as ThingKind] ?? GLYPH.other;
}

export function groupLabel(kind: string): string {
  return GROUP[kind as ThingKind] ?? GROUP.other;
}

type Listable = { id: number; kind: string; name: string; short_name?: string; aliases?: string[] };

export function groupThings<T extends Listable>(things: T[], query = ""): { kind: ThingKind; label: string; items: T[] }[] {
  const q = query.trim().toLocaleLowerCase();
  const hit = (t: T) =>
    !q || [t.name, t.short_name ?? "", ...(t.aliases ?? [])].some((n) => n.toLocaleLowerCase().includes(q));
  return KIND_ORDER.map((kind) => ({
    kind,
    label: GROUP[kind],
    items: things
      .filter((t) => (KIND_ORDER.includes(t.kind as ThingKind) ? t.kind : "other") === kind && hit(t))
      .sort((a, b) => a.name.localeCompare(b.name)),
  })).filter((g) => g.items.length > 0);
}

/** "the pier, P7 yard" or one per line → distinct names. */
export function parseAliases(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[,\n]/)) {
    const v = raw.trim();
    if (v && !seen.has(v.toLocaleLowerCase())) {
      seen.add(v.toLocaleLowerCase());
      out.push(v);
    }
  }
  return out;
}

export function thingCountLabel(n: number): string {
  return n === 0 ? "No events" : `${n} event${n === 1 ? "" : "s"}`;
}

/** The list's rows: matching the search and, when chosen, one kind; sorted by name. */
export function filterThings<T extends Listable>(things: T[], query = "", kind = ""): T[] {
  return groupThings(things, query)
    .filter((g) => !kind || g.kind === kind)
    .flatMap((g) => g.items)
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The "+ Filter" Kind options, in kind order, with how many things of each kind there are. */
export function kindOptions(things: { kind: string }[]): { value: ThingKind; label: string; count: number }[] {
  const kindOf = (k: string) => (KIND_ORDER.includes(k as ThingKind) ? k : "other");
  return KIND_ORDER.map((kind) => ({ value: kind, label: NAME[kind], count: things.filter((t) => kindOf(t.kind) === kind).length }))
    .filter((o) => o.count > 0);
}
