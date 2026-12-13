// Settings → Storage: types of the storage API and the words shown for each state (never colour alone).

export interface DriveDto {
  id: number;
  label: string;
  mount_path: string;
  status: "online" | "offline" | "read_only";
  status_label: string;
  free_bytes: number | null;
  total_bytes: number | null;
  blob_count: number;
  blob_bytes: number;
  last_seen_at: string | null;
  last_verified_at: string | null;
  last_verified_ok: boolean | null;
}

export interface MoveJobDto {
  id: number;
  target: string;
  status: "queued" | "running" | "done" | "failed";
  status_label: string;
  total: number;
  done: number;
  moved: number;
  kept_old: number;
  failed: number;
  detail: string;
  can_resume: boolean;
  requested_by: string;
  created_at: string;
  finished_at: string | null;
}

export interface MoveLogDto {
  id: number;
  sha256: string;
  size: number;
  from: string;
  to: string;
  result: "moved" | "failed" | "released";
  result_label: string;
  old_copy: "removed" | "kept" | "none";
  old_copy_label: string;
  detail: string;
  by: string | null;
  at: string;
}

export interface StorageOverview {
  main: { label: string; path: string; free_bytes: number | null; total_bytes: number | null; blob_count: number; blob_bytes: number };
  drives: DriveDto[];
  jobs: MoveJobDto[];
  moves: MoveLogDto[];
  latest_backup: { stamp: string; created_at: string; available: boolean } | null;
}

export interface StorageItem {
  label: string;
  title: string;
  size: number;
  files: number;
  stored: string[];
}

export interface MovePreview {
  target: string;
  selected: number;
  to_move: number;
  already_there: number;
  bytes: number;
  free_bytes: number | null;
  fits: boolean;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

const files = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;

/** "12 files · 3.4 GB" */
export function holdsLine(count: number, bytes: number): string {
  return `${files(count)} · ${formatBytes(bytes)}`;
}

/** "120.5 GB free of 931.3 GB", or why there is no number. */
export function spaceLine(free: number | null, total: number | null, connected = true): string {
  if (!connected) return "Space not known while the drive is not connected";
  if (free === null) return "Free space not known";
  return total === null ? `${formatBytes(free)} free` : `${formatBytes(free)} free of ${formatBytes(total)}`;
}

/** What the drive's state means for the user, in words. */
export function driveStateHelp(d: Pick<DriveDto, "status" | "blob_count">): string {
  if (d.status === "offline") {
    return d.blob_count > 0
      ? "Not connected. Its files cannot be opened until you connect it; what was read from them still works."
      : "Not connected.";
  }
  if (d.status === "read_only") return "Connected, but nothing can be written to it. Files on it can be opened.";
  return "Connected.";
}

/** One sentence for the confirm step before a move starts. */
export function previewLine(p: MovePreview): string {
  if (p.selected === 0) return "Nothing matches this selection.";
  const parts = [`${files(p.to_move)} (${formatBytes(p.bytes)}) will move to ${p.target}.`];
  if (p.already_there > 0) {
    parts.push(`${files(p.already_there)} already there; an old copy kept earlier is removed if a backup now includes it.`);
  }
  if (!p.fits) parts.push(`Not enough free space on ${p.target}.`);
  return parts.join(" ");
}

/** "Running: 3 of 10 · 3 moved, 1 old copy kept, 0 not moved" */
export function jobLine(j: Pick<MoveJobDto, "status_label" | "done" | "total" | "moved" | "kept_old" | "failed">): string {
  const kept = `${j.kept_old} old ${j.kept_old === 1 ? "copy" : "copies"} kept`;
  return `${j.status_label}: ${j.done} of ${j.total} · ${j.moved} moved, ${kept}, ${j.failed} not moved`;
}

export const jobIsActive = (j: Pick<MoveJobDto, "status">) => j.status === "queued" || j.status === "running";

/** Beside an "Original" button: where the file is when it is on a drive, and what that means. Null in the main vault. */
export function storedOnLine(storage: { drive: string; status: string } | null | undefined): string | null {
  if (!storage) return null;
  if (storage.status === "offline") {
    return `Original stored on drive ${storage.drive}, not connected. Connect the drive to open it; the extracted text still works.`;
  }
  return `Original stored on drive ${storage.drive} (connected).`;
}
