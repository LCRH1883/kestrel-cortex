export interface SpeechModel {
  name: string; revision: string; size: number; received: number; state: "ready" | "downloading" | "absent"; error: string;
}
export interface ModelList { models: SpeechModel[]; languages: string[] }
export interface Reading {
  id: number; model: string; revision: string; language: string; detected: string; created_at: string;
  run: string; state: "running" | "stopped" | "stalled" | "failed" | "done";
  done_ms: number; total_ms: number | null; line_count: number; error: string;
}
export interface Moment { start: number; end: number }
export interface TranscriptLine extends Moment { id: number; number: number; text: string; speaker: string | null; correction: string | null; revision: number | null }
export interface TranscriptPage {
  selected: number | null; readings: Reading[]; lines: TranscriptLine[]; total: number; page: number; page_size: number;
  next_ms: number | null;
}
export interface TranscriptQuery { reading?: number; line?: number; q?: string; page?: number; at?: number }
export type TranscriptAction = { action: "start"; model: string; language: string } | { action: "stop"; reading: number; run: string };

export const modelLabel = (name: string) => name.charAt(0).toUpperCase() + name.slice(1);
const languages = new Intl.DisplayNames(["en"], { type: "language" });
export const languageLabel = (code: string) => code ? languages.of(code) || code : "Detect automatically";
export function readingLabel(reading: Reading) {
  const details = reading.language ? languageLabel(reading.language) :
    reading.detected ? `${languageLabel(reading.detected)} (detected)` : "Automatic";
  return `${modelLabel(reading.model)} · ${details}`;
}

export function transcriptQuery(options: TranscriptQuery) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(options)) {
    if (value) params.set(key, String(value));
  }
  return params.size ? "?" + params.toString() : "";
}

/** Keep the engine's exact time when selecting and reopening a line, including sub-tenth spans. */
export function preciseTime(ms: number) {
  const seconds = Math.floor(ms / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const two = (value: number) => String(value).padStart(2, "0");
  const fraction = String(ms % 1000).padStart(3, "0").replace(/0{1,2}$/, "");
  return (hours ? hours + ":" + two(minutes) : String(minutes)) + ":" + two(seconds % 60) + "." + fraction;
}
