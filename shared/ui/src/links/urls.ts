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
  extra: { anchor?: number | null; claim?: string | null } = {},
) {
  return `/c/${code}/read/${enc(label)}${qs({ v: version || null, page: page || null, anchor: extra.anchor, claim: extra.claim })}`;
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
export const claimUrl = (code: string, localId: string) => `/c/${code}/claims/${enc(localId)}`;
export const propositionUrl = (code: string, localId: string) => `/c/${code}/analysis/matrix${qs({ proposition: localId })}`;
export const draftUrl = (code: string, id: number | string) => `/c/${code}/drafts/${id}`;
export const taskUrl = (code: string, id: number | string) => `/c/${code}/tasks${qs({ id })}`;
/** An authority in Arguments & law; with `pin`, one of its pinpoints (paragraph/page) is opened too. */
export const authorityUrl = (code: string, id: number | string, pin?: number | string | null) =>
  `/c/${code}/authorities${qs({ id, pin })}`;
export const argumentUrl = (code: string, id: number | string) => `/c/${code}/authorities${qs({ tab: "arguments", arg: id })}`;
export const correspondenceUrl = (code: string, label: string) => `/c/${code}/correspondence/${enc(label)}`;
/** The chats workspace; with a label, that chat export, optionally one message (`msg` = seq) and an older parse (`gen`). */
export const chatsUrl = (code: string) => `/c/${code}/chats`;
export const chatUrl = (
  code: string,
  label: string,
  at: { v?: number | null; msg?: number | null; gen?: number | null } = {},
) => `/c/${code}/chats/${enc(label)}${qs({ v: at.v, msg: at.msg, gen: at.gen })}`;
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
/** The court process timeline lane of Chronology. */
export const courtTimelineUrl = (code: string) => `/c/${code}/chronology?lane=court`;
/** The relationship map of a proceeding. */
export const analysisMapUrl = (code: string) => `/c/${code}/analysis/map`;
/** Federal legislation: the reader at one section (or an instrument's contents, or a search). */
export const legislationUrl = (
  code: string,
  at: { section?: number | string | null; inst?: number | string | null; q?: string | null } = {},
) => `/c/${code}/legislation${qs({ section: at.section, inst: at.section ? null : at.inst, q: at.q })}`;
