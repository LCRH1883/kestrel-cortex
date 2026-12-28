/**
 * Where each kind of item lives in the workbench. Every reference shown on screen
 * (EV-0042, A12, a binder leaf, a note…) links to one of these, so it can be opened,
 * opened in a new tab, and stepped back from.
 */
const enc = encodeURIComponent;

function qs(params: Record<string, string | number | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v != null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** The source reader at a page (and optionally an opened passage and the claim it is read for). */
export function readerUrl(
  code: string,
  label: string,
  version?: number | null,
  page?: number | null,
  extra: { anchor?: number | null; claim?: string | null; row?: number | null; cell?: string | null;
    reading?: number | null; line?: number | null; passage?: number | null } = {},
) {
  const row = extra.anchor ? null : extra.row;
  return `/c/${code}/read/${enc(label)}${qs({
    v: version || null, page: page || null, anchor: extra.anchor, claim: extra.claim, cell: row ? extra.cell : null, row,
    reading: extra.reading, line: extra.reading ? extra.line : null, passage: extra.reading ? extra.passage : null,
  })}`;
}

/** The case document register, optionally with one document family open. */
export const documentsUrl = (code: string, familyId?: number | string | null) =>
  familyId ? `/c/${code}/documents/${familyId}` : `/c/${code}/documents`;

/** Applications workbench, optionally with one application selected. */
export const applicationsUrl = (code: string, appId?: number | string | null) =>
  appId ? `/c/${code}/applications/${appId}` : `/c/${code}/applications`;

/** Open the document register prefilled to register an existing evidence item or correspondence attachment. */
export const registerEvidenceUrl = (code: string, evidenceLabel: string, fromCorrespondence?: string | null) =>
  `/c/${code}/documents${qs({ register_evidence: evidenceLabel, from_correspondence: fromCorrespondence })}`;

/** The evidence register with the item's details open. */
export const evidenceUrl = (code: string, label: string) => `/c/${code}/evidence/${enc(label)}`;
export const evidenceEmailUrl = (code: string, label?: string) =>
  `/c/${enc(code)}/evidence-emails${label ? "/" + enc(label) : ""}`;
/** An allegation; with `position` or `use`, that party's position or that linked passage is pointed out. */
export const claimUrl = (code: string, localId: string, at: { position?: number | string; use?: number | string } = {}) =>
  `/c/${code}/claims/${enc(localId)}${qs({ position: at.position, use: at.use })}`;
export const propositionUrl = (code: string, localId: string) => `/c/${code}/analysis/matrix${qs({ proposition: localId })}`;
export const draftUrl = (code: string, id: number | string) => `/c/${code}/drafts/${id}`;
export const taskUrl = (code: string, id: number | string) => `/c/${code}/tasks${qs({ id })}`;
/** An authority in Law; with `pin`, one of its pinpoints (paragraph/page) is opened too. */
export const authorityUrl = (code: string, id: number | string, pin?: number | string | null) =>
  `/c/${code}/authorities${qs({ id, pin })}`;
export const argumentUrl = (code: string, id: number | string) => `/c/${code}/authorities${qs({ tab: "arguments", arg: id })}`;
export const correspondenceUrl = (code: string, label: string) => `/c/${code}/correspondence/${enc(label)}`;
/** The chats workspace; with a label, that chat export, optionally one message (`msg` = seq), an older parse (`gen`),
 * or only the messages of one sender (`sender` = the name as the export wrote it). */
export const chatsUrl = (code: string) => `/c/${code}/chats`;
/** Two exports of one conversation compared: yours (`a`) and their copy (`b`). */
export const chatCompareUrl = (code: string, at: { a?: string | null; b?: string | null } = {}) =>
  `/c/${code}/chats/compare${qs({ a: at.a, b: at.b })}`;
export const chatUrl = (
  code: string,
  label: string,
  at: { v?: number | null; msg?: number | null; gen?: number | null; anchor?: number | null; sender?: string | null } = {},
) => `/c/${code}/chats/${enc(label)}${qs({ v: at.v, msg: at.msg, gen: at.gen, anchor: at.anchor, sender: at.sender })}`;
/**
 * Several chats side by side in one time-ordered scroll. `sources` = labels in column order;
 * `at` (ISO instant) or `msg` ("<col>:<seq>") is where to open; `view` = an open saved view.
 */
export const chatTimelineUrl = (
  code: string,
  at: {
    sources?: string[] | null;
    at?: string | null;
    msg?: string | null;
    group?: string | null;
    gap?: number | null;
    tz?: string | null;
    view?: number | null;
  } = {},
) =>
  `/c/${code}/chats/timeline${qs({
    sources: at.sources?.length ? at.sources.join(",") : null,
    at: at.at,
    msg: at.msg,
    group: at.group,
    gap: at.gap,
    tz: at.tz,
    view: at.view,
  })}`;
/** The binder desk, looking something up (a label, "vol 2 tab 6 leaf 137", "EV-0042 p 5"). */
export const binderLookupUrl = (code: string, q: string, edition?: number | null) =>
  `/c/${code}/binders${qs({ edition, q })}`;

/**
 * A binder location as a lookup query the binder desk understands, e.g. "edition 2 vol 2 tab 7 leaf 143".
 * Uses the edition NUMBER shown on screen (the `edition=` URL parameter is a database id instead).
 */
export function binderLocationQuery(loc: {
  edition?: number | null;
  volume?: number | string | null;
  tab?: number | string | null;
  leaf?: number | string | null;
}): string {
  const parts: string[] = [];
  if (loc.edition != null) parts.push(`edition ${loc.edition}`);
  if (loc.volume != null && loc.volume !== "") parts.push(`vol ${loc.volume}`);
  if (loc.tab != null && loc.tab !== "") parts.push(`tab ${loc.tab}`);
  if (loc.leaf != null && loc.leaf !== "") parts.push(`leaf ${loc.leaf}`);
  return parts.join(" ");
}

export const binderLocationUrl = (code: string, loc: Parameters<typeof binderLocationQuery>[0]) =>
  binderLookupUrl(code, binderLocationQuery(loc));

/** The case chronology with one event selected. */
export const chronologyEventUrl = (code: string, eventId: number | string) => `/c/${code}/chronology${qs({ event: eventId })}`;
/** Court case → Court timeline: the court process (the old Chronology ?lane=court address redirects here). */
/** Court case → Court timeline; with `date`, the court calendar opens on that court date. */
export const courtTimelineUrl = (code: string, at: { date?: number | string } = {}) =>
  `/c/${code}/court-timeline${qs({ date: at.date })}`;
/** The relationship map of a proceeding. */
export const analysisMapUrl = (code: string) => `/c/${code}/analysis/map`;
/** Federal legislation: the reader at one section (or an instrument's contents, or a search). */
export const legislationUrl = (
  code: string,
  at: { section?: number | string | null; inst?: number | string | null; q?: string | null } = {},
) => `/c/${code}/legislation${qs({ section: at.section, inst: at.section ? null : at.inst, q: at.q })}`;
