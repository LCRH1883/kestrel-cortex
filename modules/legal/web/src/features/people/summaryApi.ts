import { useQuery } from "@tanstack/react-query";
import { api, type ReviewFlag } from "@caseorg/api-client/api";
import type { MessageCounts, Tied } from "./summaryWords";

export interface ClaimName {
  local_id: string;
  title: string;
}

/** A transcript of theirs, or an account they gave that has a source. */
export interface Statement {
  kind: "transcript" | "account";
  label: string;
  url: string;
  date: string | null;
}

/** What the case's records say about one person. Nothing in it is stored. */
export interface PersonSummary extends MessageCounts {
  files: number;
  received: number;
  events: number;
  claims: ClaimName[];
  tied: Tied;
  statements: Statement[];
  last: { date: string; precision: string; label: string; kind: string; url: string } | null;
}

/** One record behind a claim, and why it is there. `date` when the day is known exactly, else `date_label`. */
export interface SpeaksRecord {
  kind: "event" | "excerpt" | "message" | "link";
  title: string;
  url: string;
  date: string | null;
  date_label: string;
  reasons: string[];
}

export interface PersonFile {
  label: string;
  title: string;
  url: string;
  date: string | null;
  precision: string;
  reasons: string[];
  flags: ReviewFlag[];
}

export interface PersonMessage {
  kind: "email" | "letter";
  label: string;
  title: string;
  url: string;
  date: string | null;
}

export interface Why {
  text: string;
  updated_at: string | null;
  /** Written on a record that was merged into this one, and not yet added to its text. */
  from_merged: { id: number; name: string; text: string }[];
}

export interface PersonProfile extends PersonSummary {
  claims_records: (ClaimName & { records: SpeaksRecord[] })[];
  no_claim_records: SpeaksRecord[];
  files_records: PersonFile[];
  /** The newest of the emails and letters they sent; the counts give the total. */
  messages_records: PersonMessage[];
  why: Why;
  party_claims: number;
  to_review: { files: { count: number; url: string } | null; chats: number };
}

const base = (code: string) => `proceedings/${encodeURIComponent(code)}`;
export const peopleSummaryKey = (code: string) => ["people-summary", code] as const;
export const personProfileKey = (code: string, id: number) => ["person-profile", code, id] as const;

/** Counts for every person of the case. The list never waits for it: `undefined` is still loading, never zero. */
export function usePeopleSummary(code: string | undefined) {
  return useQuery({
    queryKey: peopleSummaryKey(code ?? ""),
    queryFn: () => api<{ people: Record<string, PersonSummary> }>(`${base(code!)}/people-summary`),
    enabled: !!code,
    select: (d) => d.people,
  });
}

/** One person with every record behind their numbers. */
export function usePersonProfile(code: string | undefined, id: number) {
  return useQuery({
    queryKey: personProfileKey(code ?? "", id),
    queryFn: () => api<PersonProfile>(`${base(code!)}/people/${id}/profile`),
    enabled: !!code && !!id,
  });
}

/** `was` is the text the person started from: the server refuses (409) when it is no longer the saved one. */
export const saveWhy = (code: string, id: number, body: { why: string; was: string; added?: number }) =>
  api<Why>(`${base(code)}/people/${id}/why`, { method: "PUT", body: JSON.stringify(body) });
