// Citation insertion in drafts (step 8): picker search and McGill-style formatting.
// Server: GET proceedings/<code>/cite/search and cite/format. Rules live server side only.
import { api } from "@caseorg/api-client/api";

export type CiteKind = "case" | "legislation";
export type CiteFilter = "all" | CiteKind;
export type CiteForm = "full" | "short";

/** One picker row: an authority (optionally one of its pinpoints) or a legislation section. */
export interface CiteSearchRow {
  kind: CiteKind;
  authority_id?: number | null;
  pinpoint_id?: number | null;
  section_id?: number | null;
  label: string;
  sublabel?: string | null;
  preview?: string | null;
  /** True when the item is saved, pinned or noted in this proceeding ("Used in this case"). Optional; see `group`. */
  in_case?: boolean;
  used?: boolean;
  group?: string;
  /** Case rows: its text is saved and can be opened in this case, so a paragraph can be cited by number. */
  has_text?: boolean;
  /** Pinpoint rows: what it points to. */
  pin_kind?: "para" | "page";
  pin_start?: string;
  pin_end?: string;
}

export interface CiteSearchResponse {
  results: CiteSearchRow[];
}

export interface CiteSegment {
  text: string;
  italic: boolean;
}

export interface CiteFormatted {
  text: string;
  markdown: string;
  segments: CiteSegment[];
  url: string;
  kind: CiteKind;
  warnings: string[];
}

export interface CiteFormatParams {
  authority?: number | null;
  pinpoint?: number | null;
  section?: number | null;
  /** A paragraph without a saved pinpoint. `typed`: the person looked at the copy because the app was not sure. */
  pin_start?: string;
  pin_end?: string;
  typed?: boolean;
  form: CiteForm;
  short_name?: string;
  establish_short?: boolean;
}

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "" || v === false) continue;
    p.set(k, v === true ? "1" : String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const citeApi = {
  search: (code: string, q: string, kind: CiteFilter) =>
    api<CiteSearchResponse>(`proceedings/${code}/cite/search${qs({ q, kind })}`),
  format: (code: string, p: CiteFormatParams) =>
    api<CiteFormatted>(
      `proceedings/${code}/cite/format${qs(
        p.section
          ? { section: p.section, form: p.form }
          : {
              authority: p.authority,
              pinpoint: p.pinpoint,
              pin_start: p.pinpoint ? undefined : p.pin_start,
              pin_end: p.pinpoint ? undefined : p.pin_end,
              typed: p.pinpoint ? undefined : p.typed,
              form: p.form,
              short_name: p.form === "short" || p.establish_short ? p.short_name : undefined,
              establish_short: p.form === "full" ? p.establish_short : undefined,
            },
      )}`,
    ),
};

/** Whether a row belongs under "Used in this case". The server lists those first; it may flag them explicitly. */
export function isInCase(r: CiteSearchRow): boolean {
  if (r.in_case != null) return r.in_case;
  if (r.used != null) return r.used;
  if (r.group) return /case|used/i.test(r.group);
  return false;
}

/** Default short name for a case: the first party ("Bhasin v Hrynew" → "Bhasin", "R v Gladue" → "Gladue"). */
export function defaultShortName(label: string): string {
  const style = label.split(",")[0].trim();
  const parts = style.split(/\s+v\.?\s+/);
  if (parts.length < 2) return style;
  const first = parts[0].trim();
  if (/^(R|The Queen|The King|Her Majesty the Queen|His Majesty the King)$/i.test(first)) return parts[1].trim();
  return first;
}

/** TipTap/ProseMirror text nodes: each segment carries the link mark (and italic where set), then a plain space. */
export function citationNodes(c: CiteFormatted) {
  const link = { type: "link", attrs: { href: c.url, class: "rn-link" } };
  return [
    ...c.segments
      .filter((s) => s.text)
      .map((s) => ({ type: "text", text: s.text, marks: s.italic ? [link, { type: "italic" }] : [link] })),
    { type: "text", text: " " },
  ];
}

/** Markdown link for the source editor: `[*Bhasin v Hrynew*, 2014 SCC 71 at para 93](/c/C1/authorities?id=…)`. */
export function citationMarkdown(c: CiteFormatted): string {
  // The server already escapes Markdown specials ([ ] * _) in `markdown`, so it is safe as link text.
  return `[${c.markdown}](${c.url.replace(/\)/g, "%29").replace(/ /g, "%20")})`;
}
