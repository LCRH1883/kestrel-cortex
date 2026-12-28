import { pdfjs } from "react-pdf";
import { PDF_OPTIONS } from "./worker";

/** One entry of a PDF's own outline (its bookmarks), with the page it points at (null when unresolvable). */
export interface PdfOutlineEntry {
  title: string;
  page: number | null;
  children: PdfOutlineEntry[];
}

interface RawOutline {
  title: string;
  dest: string | unknown[] | null;
  items: RawOutline[];
}

const MAX_ENTRIES = 2000; // a runaway outline is cut short rather than freezing the reader

/**
 * Reads the outline stored in a PDF with pdf.js and resolves each entry to a page number. Entries that point at a
 * web link or a missing destination keep page null. Returns [] for a PDF without an outline.
 */
export async function loadPdfOutline(url: string, signal?: AbortSignal): Promise<PdfOutlineEntry[]> {
  const task = pdfjs.getDocument({ url, ...PDF_OPTIONS, withCredentials: true });
  signal?.addEventListener("abort", () => void task.destroy());
  const pdf = await task.promise;
  try {
    const raw = ((await pdf.getOutline()) ?? []) as RawOutline[];
    let budget = MAX_ENTRIES;
    const resolve = async (dest: RawOutline["dest"]): Promise<number | null> => {
      try {
        const explicit = typeof dest === "string" ? await pdf.getDestination(dest) : dest;
        const target = Array.isArray(explicit) ? explicit[0] : null;
        if (typeof target === "number") return target + 1;
        if (target && typeof target === "object") {
          return (await pdf.getPageIndex(target as Parameters<typeof pdf.getPageIndex>[0])) + 1;
        }
      } catch {
        /* a broken destination: shown without a page */
      }
      return null;
    };
    const walk = async (items: RawOutline[]): Promise<PdfOutlineEntry[]> => {
      const out: PdfOutlineEntry[] = [];
      for (const item of items) {
        if (budget-- <= 0) break;
        out.push({
          title: (item.title ?? "").trim() || "Untitled",
          page: await resolve(item.dest),
          children: await walk(item.items ?? []),
        });
      }
      return out;
    };
    return await walk(raw);
  } finally {
    void task.destroy();
  }
}
