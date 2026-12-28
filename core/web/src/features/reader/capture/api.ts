// Calls for capturing events from the reader (server/chronology/api_capture.py) and the form's local memory.

import { api } from "@caseorg/api-client/api";
import type { FoundName, MentionOption } from "./mentions";

export interface FoundDate {
  written: string;
  /** Every reading the wording allows: YYYY-MM-DD, YYYY-MM or --MM-DD (no year). */
  readings: string[];
  ambiguous: boolean;
  /** First full reading as the form's start value ("" when the wording has no year). */
  date: string;
  precision: "day" | "month" | "unknown";
}

export interface Prefill {
  dates: FoundDate[];
  names: FoundName[];
  /** Places and things of the case named in the text. */
  things: FoundName[];
}

export type NewNameKind = "person" | "organization" | "place" | "object" | "document_not_held" | "other";

/** A person or organisation of the case, for the @ picker and the hover panel. */
export interface CasePerson extends MentionOption {
  kind: "person" | "organization";
  roles: string[];
  side: "" | "ours" | "opposing" | "neutral";
  side_label: string;
}

export interface EventBrief {
  id: number;
  description: string;
  date_label: string;
  kind: "core" | "context";
}

const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

export const captureApi = {
  prefill: (code: string, text: string) => api<Prefill>(`proceedings/${code}/capture/prefill`, post({ text })),
  people: (code: string) => api<CasePerson[]>(`proceedings/${code}/capture/people`),
  /** A new person, organisation, place or thing of the case, from selected words; returned as a picker option. */
  newName: (code: string, name: string, kind: NewNameKind) =>
    api<MentionOption>(`proceedings/${code}/capture/new-name`, post({ name, kind })),
  recent: (code: string, q = "") =>
    api<EventBrief[]>(`proceedings/${code}/events/recent${q.trim() ? `?${new URLSearchParams({ q: q.trim() })}` : ""}`),
};

/** The allegation (issue) last linked from this browser, per case: the next new event starts with it. */
const issueKey = (code: string) => `cortex.capture.issue.${code}`;

export function lastIssue(code: string, store: Pick<Storage, "getItem"> | undefined = globalThis.localStorage): string | undefined {
  try {
    return store?.getItem(issueKey(code)) || undefined;
  } catch {
    return undefined;
  }
}

export function rememberIssue(code: string, claim: string | undefined, store: Pick<Storage, "setItem" | "removeItem"> | undefined = globalThis.localStorage) {
  try {
    if (claim) store?.setItem(issueKey(code), claim);
    else store?.removeItem(issueKey(code));
  } catch {
    /* private mode or storage full: nothing to remember */
  }
}
