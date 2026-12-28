// What witnesses said about a person, place or thing: transcript lines of the case that name it (Testimony tabs).

import { api } from "@caseorg/api-client/api";

export interface TestimonyLine {
  transcript_id: number;
  label: string;
  title: string;
  taken_on: string | null;
  witness: string;
  page: number;
  line: number;
  speaker: string;
  text: string;
  /** The name the line used. */
  name: string;
}

export type TestimonyAbout = { person: number } | { thing: number };

export const testimonyApi = {
  mentions: (code: string, about: TestimonyAbout) =>
    api<TestimonyLine[]>(
      `proceedings/${encodeURIComponent(code)}/transcripts/mentions?${new URLSearchParams(
        "person" in about ? { person: String(about.person) } : { thing: String(about.thing) },
      )}`,
    ),
};

/** The transcript reader at that page:line. */
export const transcriptLineUrl = (code: string, t: Pick<TestimonyLine, "transcript_id" | "page" | "line">) =>
  `/c/${encodeURIComponent(code)}/transcripts?${new URLSearchParams({ t: String(t.transcript_id), at: `${t.page}:${t.line}` })}`;

/** Lines grouped by transcript, in the order they came (by label, then reading order). */
export function byTranscript(lines: TestimonyLine[]): { label: string; title: string; witness: string; lines: TestimonyLine[] }[] {
  const groups = new Map<number, { label: string; title: string; witness: string; lines: TestimonyLine[] }>();
  for (const l of lines) {
    const g = groups.get(l.transcript_id) ?? { label: l.label, title: l.title, witness: l.witness, lines: [] };
    g.lines.push(l);
    groups.set(l.transcript_id, g);
  }
  return [...groups.values()];
}
