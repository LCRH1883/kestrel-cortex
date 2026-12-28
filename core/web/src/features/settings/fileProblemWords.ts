export interface FileProblem {
  /** The stored version's id. */
  id: number;
  label: string;
  title: string;
  version: number;
  status: string;
  status_label: string;
  failed_step: string;
  error: string;
  /** Cases, drafts, binders, productions, Trash or Inbox; no `url` when it cannot be opened from here. */
  where: { name: string; url: string | null }[];
}

export interface FileProblemList {
  files: FileProblem[];
  total: number;
  hidden: number;
}

export const problemWords = (f: Pick<FileProblem, "status_label" | "error">) =>
  f.error ? `${f.status_label}: ${f.error}` : f.status_label;

/** Files that are counted but not named. */
export function hiddenWords(hidden: number): string {
  if (!hidden) return "";
  return hidden === 1
    ? "1 file is not named here: it is sealed, or no case may use it."
    : `${hidden} files are not named here: they are sealed, or no case may use them.`;
}

export const totalWords = (checked: number, total: number) =>
  total > checked ? `This list covers the newest ${checked} of ${total}.` : "";
