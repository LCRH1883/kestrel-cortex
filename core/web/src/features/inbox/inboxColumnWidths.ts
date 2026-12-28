export const INBOX_SELECTION_WIDTH = 40;

const MAIL_WIDTHS = {
  from: { width: 174, min: 86 },
  subject: { width: 330, min: 112 },
  sent: { width: 118, min: 80 },
  label: { width: 100, min: 76 },
  kind: { width: 74, min: 60 },
  status: { width: 142, min: 78 },
  proceedings: { width: 92, min: 64 },
  suggested: { width: 206, min: 160 },
  flags: { width: 64, min: 56 },
  added: { width: 114, min: 80 },
} as const;
const FILE_WIDTHS = {
  label: { width: 96, min: 76 },
  subject: { width: 240, min: 112 },
  kind: { width: 72, min: 60 },
  status: { width: 128, min: 78 },
  proceedings: { width: 72, min: 56 },
  flags: { width: 60, min: 40 },
  added: { width: 118, min: 80 },
} as const;
export const MAX_WIDTH = 1200;

export type DataColumn = keyof typeof MAIL_WIDTHS;
export type Widths = Partial<Record<DataColumn, number>>;
type WidthSpecs = Partial<Record<DataColumn, { width: number; min: number }>>;

function resolveWidths(specs: WidthSpecs, saved: Widths): Widths {
  return Object.fromEntries(Object.entries(specs).map(([key, spec]) => {
    const width = saved[key as DataColumn];
    return [key, typeof width === "number" && Number.isFinite(width)
      ? Math.round(Math.min(MAX_WIDTH, Math.max(spec.min, width))) : spec.width];
  })) as Widths;
}

/** Keep file and mail columns independent, including the width of the row selection gutter. */
export function inboxColumnWidths(correspondence: boolean, saved: Widths) {
  const specs: WidthSpecs = correspondence ? MAIL_WIDTHS : FILE_WIDTHS;
  const widths = resolveWidths(specs, saved);
  return {
    specs,
    widths,
    scrollWidth: INBOX_SELECTION_WIDTH + Object.values(widths).reduce((sum, width) => sum + width, 0),
  };
}

/** Columns that leave first when the table is wider than its place; the row's second line then says what they said. */
const STEP_ASIDE: DataColumn[] = ["added", "flags", "kind", "label", "sent"];
const SUBJECT_LEAST = 190;

/** Under this width a list with a one-column form shows only that one. */
export const compactUnder = (keys: DataColumn[]) => (keys.includes("suggested") ? 610 : 470);

/**
 * The columns that fit `available` pixels, and the width of the item or subject column: it takes the room that is
 * left unless the person set its width. Nothing steps aside before the table has been measured (0).
 */
export function fitInboxColumns(correspondence: boolean, keys: DataColumn[], saved: Widths, available: number): {
  shown: DataColumn[]; subject: number;
} {
  const { widths } = inboxColumnWidths(correspondence, saved);
  const least = saved.subject === undefined ? SUBJECT_LEAST : widths.subject!;
  const others = (list: DataColumn[]) => INBOX_SELECTION_WIDTH +
    list.reduce((sum, key) => sum + (key === "subject" ? 0 : widths[key] ?? 0), 0);
  let shown = keys;
  for (const key of STEP_ASIDE) {
    if (!available || others(shown) + least <= available) break;
    // A file's label is how it is known: only the mail list, which shows it under the subject, can drop it.
    if (key === "label" && !correspondence) continue;
    // The day goes only to make room for the suggested case and its File button.
    if (key === "sent" && !keys.includes("suggested")) continue;
    shown = shown.filter((k) => k !== key);
  }
  const subject = saved.subject === undefined ? Math.max(least, available - others(shown)) : least;
  return { shown, subject };
}
