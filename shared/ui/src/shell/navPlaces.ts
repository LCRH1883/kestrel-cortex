/**
 * The main navigation: Overview and the Inbox on top (they serve the whole case), then three groups, one for each
 * process in a case: the Evidence (what you have), the Investigation (what happened and what it proves) and the
 * Court case (the court process: its documents, timeline, correspondence, law and binders). Settings at the foot.
 * A place may hold a few screens ("subs"); they show under it while it is open.
 * One home per screen: every screen in the app belongs to exactly one place.
 * Pure data and matching, so it can be tested without a browser.
 */

export type NavIcon =
  | "overview"
  | "inbox"
  | "evidence"
  | "correspondence"
  | "chronology"
  | "people"
  | "claims"
  | "court"
  | "law"
  | "drafts"
  | "settings";

/**
 * A screen inside a place. `to` gets the open case's code; screens outside any case ignore it. `id` names a screen
 * the app can show a count beside (how many items wait there).
 */
export type NavSub = { label: string; to: (code: string) => string; match: RegExp; needsCase?: boolean; id?: string };

export type NavPlace = {
  key: NavIcon;
  label: string;
  /** Short help shown in the collapsed sidebar's tooltip. */
  hint: string;
  subs: NavSub[];
};

export type NavGroup = { label: string | null; places: NavPlace[] };

const c = (code: string) => `/c/${encodeURIComponent(code)}`;
/** A screen inside the open case. */
/** The views that used to sit on one Analysis tab bar now belong to the place they are about (their URLs stay). */
const an = (views: string) => new RegExp(`^/c/[^/]+/analysis/(${views})(/|$)`);

const inCase = (path: string, match: RegExp, label: string): NavSub => ({
  label,
  to: (code) => `${c(code)}${path}`,
  match,
  needsCase: true,
});

export const NAV_GROUPS: NavGroup[] = [
  {
    label: null,
    places: [
      {
        key: "overview",
        label: "Overview",
        hint: "The case: next steps, tasks and notes",
        subs: [
          // Home also opens the full list behind "Needs your attention" (case insights).
          inCase("/case", /^\/c\/[^/]+\/?(case\/?)?$|^\/c\/[^/]+\/analysis\/overview(\/|$)/, "Home"),
          inCase("/tasks", /^\/c\/[^/]+\/tasks(\/|$)/, "Tasks"),
          // Every note of the case; the old Case notes box (/case/notes) leads here.
          inCase("/notes", /^\/c\/[^/]+\/(notes(\/|$)|case\/notes\/?$)/, "Notes"),
          inCase("/case/linked", /^\/c\/[^/]+\/case\/linked\/?$/, "Linked cases"),
          // All cases and Deleted cases (/case/all, /case/trash) open from the case menu in the top bar.
        ],
      },
      {
        key: "inbox",
        label: "Inbox",
        hint: "New files, mail and AI suggestions waiting for you, and the AI agent runs behind them",
        subs: [
          {
            id: "inbox-files",
            label: "Files",
            to: (code) => (code ? `${c(code)}/inbox` : "/inbox"),
            match: /^\/(c\/[^/]+\/)?inbox(\/|$)/,
          },
          { id: "inbox-mail", label: "Mail", to: () => "/correspondence/inbox", match: /^\/correspondence\/inbox\/?$/ },
          // The old AI screen's address (/ai) and the analysis suggestions address count as this screen.
          {
            ...inCase("/suggestions", /^\/c\/[^/]+\/(suggestions|ai|analysis\/suggestions)(\/|$)/, "AI suggestions"),
            id: "inbox-ai",
          },
          // Sandboxed CLI agent runs (tree audit 2026-12-17: it had no sidebar home, only the ✦ AI view).
          inCase("/agents", /^\/c\/[^/]+\/agents(\/|$)/, "Agent runs"),
        ],
      },
    ],
  },
  {
    label: "Evidence",
    places: [
      {
        key: "evidence",
        label: "Evidence",
        hint: "Files, emails, chats and transcripts that are evidence",
        subs: [
          inCase("/evidence", /^\/c\/[^/]+\/(evidence|read)(\/|$)/, "Files"),
          inCase("/evidence-emails", /^\/c\/[^/]+\/evidence-emails(\/|$)/, "Email"),
          inCase("/chats", /^\/c\/[^/]+\/chats(\/|$)/, "Chats"),
          // Examinations and hearings read as pages of numbered lines, with excerpts for court (CF5).
          inCase("/transcripts", /^\/c\/[^/]+\/transcripts(\/|$)/, "Transcripts"),
          // Statement transactions, names and dates, and referenced material read out of evidence files.
          inCase("/analysis/documents", an("documents"), "Found in files"),
        ],
      },
    ],
  },
  {
    label: "Investigation",
    places: [
      {
        key: "chronology",
        label: "Chronology",
        hint: "What happened, in order",
        subs: [
          inCase("/chronology", /^\/c\/[^/]+\/chronology(\/|$)/, "List"),
          inCase("/analysis/timeline", an("timeline|storyline|compare"), "Timeline"),
          inCase("/analysis/map", an("map"), "Map"),
          inCase("/analysis/key-events", an("key-events"), "Key events"),
          inCase("/analysis/incidents", an("incidents"), "Incidents"),
          inCase("/analysis/statement-comparisons", an("statement-comparisons"), "Statement comparisons"),
        ],
      },
      {
        key: "people",
        label: "People & things",
        hint: "Everyone in this case: parties, groups, witnesses and others; and places and things",
        subs: [
          // Everyone, with their roles in this case and where they appear in its chats.
          inCase("/people", /^\/(c\/[^/]+\/)?people(\/|$)/, "Everyone"),
          // Where each kind of role is added and edited.
          inCase("/case/parties", /^\/c\/[^/]+\/case\/(parties|groups)\/?$/, "Parties & groups"),
          inCase("/case/people", /^\/c\/[^/]+\/case\/people\/?$/, "Witnesses & others"),
          // Places, objects, documents not held and other things (never parties).
          inCase("/things", /^\/c\/[^/]+\/things(\/|$)/, "Places & things"),
        ],
      },
      {
        key: "claims",
        label: "Claims & proof",
        hint: "Each claim, what proves it and the gaps in the evidence",
        subs: [
          inCase("/claims", /^\/c\/[^/]+\/claims(\/|$)/, "Claims"),
          inCase("/analysis/matrix", /^\/c\/[^/]+\/analysis(\/(matrix(\/.*)?)?)?$/, "Issue matrix"),
          inCase("/analysis/proof", an("proof"), "Proof map"),
          inCase("/analysis/gaps", an("gaps"), "Missing evidence"),
        ],
      },
    ],
  },
  {
    label: "Court case",
    places: [
      {
        key: "court",
        label: "Court case",
        hint: "The court process: lawyers, pleadings, orders, affidavits and applications",
        subs: [
          // The court and title, and what is being asked for.
          inCase("/case/details", /^\/c\/[^/]+\/case\/(details|relief)\/?$/, "Details"),
          // Who acts for whom on the court record (tree test 2026-12-17: looked for them under Court case).
          inCase("/case/lawyers", /^\/c\/[^/]+\/case\/lawyers\/?$/, "Lawyers"),
          // Filings, service, hearings and orders; the next court date sits at the top.
          inCase("/court-timeline", /^\/c\/[^/]+\/court-timeline(\/|$)/, "Court timeline"),
          inCase("/documents", /^\/c\/[^/]+\/documents(\/|$)/, "Documents"),
          inCase("/applications", /^\/c\/[^/]+\/applications(\/|$)/, "Applications"),
          // Follow-ups court documents raise (amended pleadings, undated documents, oral amendments).
          { ...inCase("/document-checks", /^\/c\/[^/]+\/document-checks(\/|$)/, "Document checks"), id: "court-checks" },
          // Numbered sets of documents given to the other side: check, freeze, export (production plan §6).
          inCase("/productions", /^\/c\/[^/]+\/productions(\/|$)/, "Productions"),
        ],
      },
      {
        key: "correspondence",
        label: "Correspondence",
        hint: "Letters and emails about the case, with the other side, the registry and the court",
        subs: [inCase("/correspondence", /^\/c\/[^/]+\/(correspondence|letters)(\/|$)/, "Correspondence")],
      },
      {
        key: "law",
        label: "Law",
        hint: "Case law and legislation",
        subs: [
          inCase("/authorities", /^\/c\/[^/]+\/authorities(\/|$)/, "Case law"),
          inCase("/legislation", /^\/c\/[^/]+\/legislation(\/|$)/, "Legislation"),
        ],
      },
      {
        key: "drafts",
        label: "Drafts & binders",
        hint: "Your writing and the hearing binders",
        subs: [
          inCase("/drafts", /^\/c\/[^/]+\/drafts(\/|$)/, "Drafts"),
          inCase("/binders", /^\/c\/[^/]+\/binders(\/|$)/, "Binders"),
          inCase("/analysis/exports", an("exports"), "Print & share"),
        ],
      },
    ],
  },
];

export const SETTINGS_PLACE: NavPlace = {
  key: "settings",
  label: "Settings",
  hint: "App settings and system health",
  subs: [
    { label: "Settings", to: () => "/settings", match: /^\/settings(\/|$)/ },
    { label: "System health", to: () => "/health", match: /^\/health(\/|$)/ },
  ],
};

export const ALL_PLACES: NavPlace[] = [...NAV_GROUPS.flatMap((g) => g.places), SETTINGS_PLACE];

/** The place and screen the address belongs to; nothing for screens outside the navigation (search, capture). */
export function activeNav(pathname: string): { place: NavPlace; sub: NavSub } | null {
  for (const place of ALL_PLACES)
    for (const sub of place.subs) if (sub.match.test(pathname)) return { place, sub };
  return null;
}

/** Where a sub opens. Without an open case, a case screen falls back to the start page. */
export function subHref(sub: NavSub, code: string | undefined): string {
  if (sub.needsCase && !code) return "/";
  return sub.to(code ?? "");
}
