// Pure helpers for Find deadlines in the AI view (tested with node --test).

/** An email or letter label such as COR-0016; letters written here ("letter-12") and blanks are not. */
export const isItemLabel = (key: string | undefined): key is string => !!key && /^[A-Z][A-Z0-9]*-\d+$/.test(key);

/** What the job reads: one email or letter (with its attachments), or the case's newest messages. */
export const deadlineTarget = (label: string | undefined) => (isItemLabel(label) ? label : "newest");

/** The button's words. */
export const findDeadlinesWords = (target: string) =>
  target === "newest" ? "Find deadlines in the newest emails and letters…" : `Find deadlines in ${target}…`;

/** The open email with its attachments, as the AI view's selection: "COR-0016 and 2 attachments". */
export function emailSelection(label: string, attachments: string[]): { labels: string[]; title: string } {
  const more = attachments.filter((a) => a && a !== label);
  const labels = [label, ...new Set(more)];
  const n = labels.length - 1;
  return { labels, title: n === 0 ? label : `${label} and ${n} ${n === 1 ? "attachment" : "attachments"}` };
}
