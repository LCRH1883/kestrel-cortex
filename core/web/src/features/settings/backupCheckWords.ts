/** What "Check this backup" found, in words. Pure, tested with node --test. */

export interface BackupCheck {
  ok: boolean;
  problem: "damaged" | "newer" | "no_space" | "missing" | "failed" | "unreadable" | "tool" | null;
  part?: string;
  detail: string;
  version?: string | null;
  records?: number;
  files?: number;
  /** False for a backup made before record counts were saved with it. */
  counts_compared?: boolean;
  files_away?: number;
  files_missing?: number;
}

const PARTS: Record<string, string> = {
  archive: "The file itself is not as it was saved.",
  incomplete: "A part of it is missing.",
  database: "The database part cannot be read as it was saved.",
  files: "At least one evidence file in it is not as it was saved.",
  counts: "It does not hold as many records as when it was made.",
};

const number = (n: number) => n.toLocaleString("en-CA");
const files = (n: number) => `${number(n)} ${n === 1 ? "file" : "files"}`;

export function checkTitle(c: BackupCheck): string {
  if (!c.ok) return c.detail;
  return c.files_missing || c.files_away ? "This backup is good, but not every file is in it." : "This backup is good.";
}

export function checkTone(c: BackupCheck): "ok" | "warn" | "bad" {
  if (c.problem === "damaged") return "bad";
  return c.ok && !c.files_missing && !c.files_away ? "ok" : "warn";
}

/** The lines under the title. */
export function checkLines(c: BackupCheck): string[] {
  const part = PARTS[c.part ?? ""];
  if (!c.ok) return c.problem === "damaged" && part ? [part] : [];
  const out = [
    `Every file matches its fingerprint, and the whole database part can be read: ${number(c.records ?? 0)} records, ` +
      `${files(c.files ?? 0)}.`,
  ];
  if (!c.counts_compared) {
    out.push("It was made before the app saved record counts, so the number of records could not be compared.");
  }
  if (c.files_away) {
    out.push(
      `${files(c.files_away)} on an evidence drive ${c.files_away === 1 ? "is" : "are"} not in it. ` +
        "Keep the drive, or a backup made with it connected.",
    );
  }
  if (c.files_missing) {
    out.push(
      `${files(c.files_missing)} listed in the database ${c.files_missing === 1 ? "was" : "were"} already missing ` +
        "when it was made.",
    );
  }
  return out;
}
