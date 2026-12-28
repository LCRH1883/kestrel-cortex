import type { VersionSummary } from "@caseorg/api-client/api";

type FileInfo = Pick<VersionSummary, "kind" | "reader_kind" | "storage" | "extraction">;

/** Only images and PDFs can preview their original bytes. Everything else uses a scoped reading. */
export function previewMode(version: FileInfo | null | undefined) {
  if (!version) return "missing";
  const { storage, extraction } = version;
  const kind = version.reader_kind ?? version.kind;
  const offline = storage?.status === "offline";
  if (kind === "image") return offline ? "offline" : "image";
  if (kind === "chat") return "chat";
  if (["pdf", "docx", "email"].includes(kind) &&
      extraction?.status === "ready" && extraction.has_reading_copy) return "reading";
  if (kind === "pdf") return offline ? "offline" : "pdf";
  if (!["markdown", "html", "docx", "email", "csv", "xlsx", "ods", "odt", "rtf"].includes(kind)) return "unsupported";
  if (!extraction) return "unavailable";
  if (extraction.generation === 1) {
    if (extraction.status === "pending" || extraction.status === "running") return "pending";
    if (extraction.status === "failed" || extraction.status === "unsupported") return "unavailable";
  }
  // On a failed or pending re-read the server can still return an earlier published reading.
  return "sample";
}
