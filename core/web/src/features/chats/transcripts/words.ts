/** Words for transcripts of voice notes: every state is said in words, never by colour alone. Pure, so it is tested. */

export type TranscriptStatus = "candidate" | "checked" | "rejected";
export type TranscriptJobStatus = "queued" | "running" | "done" | "failed" | "cancelled";
/** [start seconds, end seconds, text] as the speech model wrote it. */
export type Segment = [number, number, string];

export interface Transcript {
  id: number;
  /** The file of the chat export (media file id) this is a transcript of. */
  media: number;
  status: TranscriptStatus;
  status_label: string;
  language: string;
  /** True when the user set the language; false when the model detected it. */
  language_set: boolean;
  /** The text shown: the model's, or the user's correction. */
  text: string;
  /** What the model wrote. Never changed. */
  machine_text: string;
  corrected: boolean;
  segments: Segment[];
  duration_s: number | null;
  engine: string;
  model: string;
  model_sha256: string;
  audio_sha256: string;
  decided_by: string | null;
  decided_at: string | null;
  /** Other transcripts of the same file (another model, another language setting). */
  others: number;
}

export interface TranscriptJob {
  job_id: string;
  status: TranscriptJobStatus;
  status_label: string;
  done: number;
  total: number;
  cancel_requested: boolean;
  model: string;
  include_video: boolean;
  language: string;
  /** Files the run skipped, and why. Nothing was saved for those. */
  problems: { media: number; name: string; reason: string }[];
  error: string;
  created_at: string;
  finished_at: string | null;
}

export interface ChatTranscripts {
  engine: { name: string; available: boolean };
  /** The installed speech model a run would use, or null when none is installed. */
  model: string | null;
  counts: { voice_notes: number; videos: number; voice_missing: number; video_missing: number } & Record<TranscriptStatus, number>;
  transcripts: Transcript[];
  job: TranscriptJob | null;
}

export const jobActive = (job: TranscriptJob | null | undefined) => job?.status === "queued" || job?.status === "running";

/** "Transcript · large-v3-turbo · not checked", and "corrected by hand" when the text is no longer the model's. */
export function transcriptLabel(t: Pick<Transcript, "model" | "status_label" | "corrected">): string {
  return `Transcript · ${t.model} · ${t.status_label.toLowerCase()}${t.corrected ? " · corrected by hand" : ""}`;
}

/** "Korean (detected)" is not attempted: the code is shown as it is, with how it was arrived at. */
export function languageWords(t: Pick<Transcript, "language" | "language_set">): string {
  if (!t.language) return "language not known";
  return `language ${t.language} (${t.language_set ? "set by you" : "detected"})`;
}

/** 75.4 -> "1:15"; 3725 -> "1:02:05". */
export function timeWords(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const pad = (n: number) => String(n).padStart(2, "0");
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`;
}

/** The newest run in one line. */
export function jobWords(job: TranscriptJob): string {
  const files = `${job.done} of ${job.total} file${job.total === 1 ? "" : "s"}`;
  if (jobActive(job)) return job.cancel_requested ? "Stopping…" : `${job.status_label} · ${files} · ${job.model}`;
  const skipped = job.problems.length ? `, ${job.problems.length} skipped` : "";
  return `Last run: ${job.status_label.toLowerCase()}, ${files}${skipped}`;
}

/** Why "Transcribe" can't be used right now, or null when it can. */
export function blockedWords(data: Pick<ChatTranscripts, "engine" | "model"> | undefined): string | null {
  if (!data) return "Loading…";
  if (!data.engine.available) return "The speech-to-text engine is not installed on this installation.";
  if (!data.model) return "No speech model is installed yet. Download one under Settings › Local AI: speech.";
  return null;
}

export function byMedia(data: ChatTranscripts | undefined): Map<number, Transcript> {
  return new Map((data?.transcripts ?? []).map((t) => [t.media, t]));
}

/** Bytes as "486 MB" / "1.6 GB" (model sizes). */
export function bigSizeWords(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} KB`;
}
