/** Plain words for System health. Pure functions, so they can be tested with node --test. */
import type { CoverageCounts, HealthCheck } from "@caseorg/api-client/api";

/** Each service: its name, what it means while it works, and what does not work while it doesn't. */
const SERVICES: Record<string, { name: string; ok: string; bad: string }> = {
  database: { name: "Database", ok: "Answering normally", bad: "Nothing can be opened or saved" },
  database_security: { name: "Database protection", ok: "Read the details to see what is protected", bad: "The database is not fully protected" },
  pgvector: { name: "Meaning search store (pgvector)", ok: "Ready for search by meaning", bad: "Search by meaning cannot be used" },
  pg_trgm: { name: "Close-match search (pg_trgm)", ok: "Finds words spelled a little differently", bad: "Misspelled words are not found" },
  worker: { name: "Background worker", ok: "Reads new files in the background", bad: "New files wait and are not read" },
  vault: { name: "File vault", ok: "Originals can be read and stored", bad: "Files cannot be read or stored" },
  disk_encryption: { name: "Disk encryption", ok: "The disk is locked when the computer is off", bad: "Someone with the disk could read it" },
  file_detection: { name: "File type detection", ok: "Recognises what each file is", bad: "New files cannot be checked on import" },
  agent_data: { name: "AI agent data folder", ok: "Kept apart from your evidence", bad: "Command-line agents cannot run safely" },
  agent_claude: { name: "Claude Code (AI agent)", ok: "Can be used for agent runs", bad: "Cannot be used for agent runs" },
  agent_codex: { name: "Codex CLI (AI agent)", ok: "Can be used for agent runs", bad: "Cannot be used for agent runs" },
  agent_gemini: { name: "Gemini CLI (AI agent)", ok: "Can be used for agent runs", bad: "Cannot be used for agent runs" },
  ocr: { name: "Reading scanned pages (OCR)", ok: "Reads English and Korean scans", bad: "Some scanned pages cannot be read" },
  ocrmypdf: { name: "Searchable PDFs (OCRmyPDF)", ok: "Adds text to scanned pages", bad: "Scanned PDFs do not become searchable" },
  ghostscript: { name: "Ghostscript (used by OCR)", ok: "Ready", bad: "Scanned PDFs do not become searchable" },
  libreoffice: { name: "Word files to PDF (LibreOffice)", ok: "Word files get a reading copy", bad: "Word files have no reading copy" },
  pandoc: { name: "Document converter (Pandoc)", ok: "Drafts can be exported", bad: "Some drafts cannot be exported" },
  qpdf: { name: "PDF tools (qpdf)", ok: "Ready", bad: "Some PDFs cannot be put together" },
  pg_tools: { name: "Database backup tools", ok: "Backups can include the database", bad: "Backups cannot be made" },
  search_index: { name: "Search coverage", ok: "Every file can be searched", bad: "Some files are not searchable yet" },
  ai: { name: "AI models", ok: "See the details", bad: "AI answers are not available" },
};

export type ServiceState = "attention" | "working" | "not_checked";

export const serviceState = (c: HealthCheck): ServiceState =>
  c.status === "not_checked" ? "not_checked" : c.ok ? "working" : "attention";

export const STATE_WORDS: Record<ServiceState, { title: string; tone: "ok" | "warn" | "neutral" }> = {
  attention: { title: "Needs attention", tone: "warn" },
  working: { title: "Working", tone: "ok" },
  not_checked: { title: "Not checked", tone: "neutral" },
};

export const serviceName = (key: string) => SERVICES[key]?.name ?? key.replace(/_/g, " ");

/** What the service's state means for the person using the app. */
export function serviceMeaning(key: string, c: HealthCheck): string {
  const words = SERVICES[key];
  const state = serviceState(c);
  if (state === "not_checked") return "The app does not look at this here";
  if (!words) return state === "working" ? "Ready" : "Read the details";
  return state === "working" ? words.ok : words.bad;
}

/** The command a check's own message tells someone to run ("… Start it with: docker compose up worker"). */
export function fixCommand(detail: string): string | null {
  return /(?:Start|Run|Fix) it with: (.+?)\.?$/.exec(detail)?.[1] ?? null;
}

/** The first and shortest part of a check's message, for the grey line under its name. */
export function shortDetail(detail: string): string {
  const plain = detail.replace(/^WARNING: /, "");
  return plain.split(/(?:[;.] | \()/)[0].replace(/\.$/, "");
}

/** Coverage counts, in processing order. */
export const BUCKETS: { key: keyof CoverageCounts; label: string; warn?: boolean }[] = [
  { key: "pending", label: "Waiting" },
  { key: "running", label: "Processing" },
  { key: "ready", label: "Ready (searchable)" },
  { key: "needs_review", label: "Needs review / partial", warn: true },
  { key: "failed", label: "Failed", warn: true },
  { key: "unsupported", label: "Not processed yet" },
];
