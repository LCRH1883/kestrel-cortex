// Voice-note transcripts in the side-by-side timeline: what a message that sent a voice note carries when its column
// shows a translation layer, and the lines a copied message gets for them. A transcript is its own entry under the
// message, never part of its text. No imports: tested with node --test.

/** The layer's translation of a checked transcript. A rejected one is not sent by the API. */
export interface TranscriptTranslationShown {
  id: number;
  layer: number;
  target_language: string;
  text: string;
  status: string;
  status_label: string;
  /** How this text was made: "Local AI", "Typed by hand". */
  method_label: string;
  note?: string;
  /** The transcript was corrected after this was written: it translates an earlier text. */
  stale: boolean;
}

/** The checked transcript of one file a message sent (a voice note, or a video's sound). */
export interface TimelineTranscript {
  id: number;
  /** The file of the chat export (media file id), and its name. */
  media: number;
  name: string;
  text: string;
  language: string;
  language_set: boolean;
  model: string;
  status: string;
  status_label: string;
  corrected: boolean;
  decided_by: string | null;
  translation: TranscriptTranslationShown | null;
}

export const STALE_WORDS = "made from an earlier text of this transcript";

/** The translation that is shown under a transcript: none when there is none, it was rejected, or it is empty. */
export function shownTranslation(t: Pick<TimelineTranscript, "translation">): TranscriptTranslationShown | null {
  const x = t.translation;
  return x && x.status !== "rejected" && x.text ? x : null;
}

const indent = (text: string) => text.replace(/\n/g, "\n    ");

/**
 * The lines a copied message gets after it for the transcripts shown under it, each labelled in words:
 * "    [transcript of PTT-1.opus · large-v3-turbo · checked] <text>" and, when a translation is shown,
 * "    [translation · Local AI · To review] <text>".
 */
export function transcriptLines(list: TimelineTranscript[] | null | undefined): string[] {
  const out: string[] = [];
  for (const t of list ?? []) {
    if (t.status !== "checked" || !t.text) continue;
    const how = [t.model, t.status_label.toLowerCase(), t.corrected ? "corrected by hand" : ""].filter(Boolean).join(" · ");
    out.push(`    [transcript of ${t.name} · ${how}] ${indent(t.text)}`);
    const x = shownTranslation(t);
    if (x) {
      const made = [x.method_label, x.status_label, x.stale ? STALE_WORDS : ""].filter(Boolean).join(" · ");
      out.push(`    [translation · ${made}] ${indent(x.text)}`);
    }
  }
  return out;
}

/** A message's copied lines, followed by the lines of the transcripts shown under it. */
export function withTranscriptLines(line: string, list: TimelineTranscript[] | null | undefined): string {
  return [line, ...transcriptLines(list)].join("\n");
}
