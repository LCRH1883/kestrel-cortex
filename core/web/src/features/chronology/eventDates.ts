/** Dates of events as people read them, and the month headings of the list. Pure; tested without a browser. */

import { currentDateStyle, formatDate, zoneName } from "@caseorg/ui/time/zoneTime.ts";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const FULL_DATE = new RegExp(`\\b(${MONTHS.join("|")}) (\\d{1,2}), (\\d{4})\\b`, "g");
const TWO_DAYS = /(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})( – | and )(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})/;

/**
 * The server's date label in the chosen date style: "March 12, 2024, 14:05 (America/Vancouver)" reads
 * "12 Mar 2024, 14:05". A zone is named only when it is not the app's own. Two days share what they have in common:
 * "11–15 Mar 2024", "Between 1 and 9 Mar 2024". Months, years and qualifiers are left as they are.
 */
export function dateText(label: string | null | undefined): string {
  if (!label) return "";
  let out = label.replace(FULL_DATE, (_, month: string, day: string, year: string) =>
    formatDate(`${year}-${String(MONTHS.indexOf(month) + 1).padStart(2, "0")}-${day.padStart(2, "0")}`));
  if (currentDateStyle() === "D MMM YYYY") {
    out = out.replace(TWO_DAYS, (all, d1: string, m1: string, y1: string, joiner: string, d2: string, m2: string, y2: string) => {
      if (y1 !== y2) return all;
      if (m1 !== m2) return `${d1} ${m1}${joiner}${d2} ${m2} ${y2}`;
      return joiner === " – " ? `${d1}–${d2} ${m2} ${y2}` : `${d1}${joiner}${d2} ${m2} ${y2}`;
    });
  }
  const zone = zoneName();
  return zone ? out.replace(` (${zone})`, "") : out;
}

interface Placed {
  dated: boolean;
  date_start: string | null;
  precision: string;
}

export interface MonthGroup<T> {
  key: string;
  title: string;
  /** "Nothing recorded in April", for whole months missing before this one. */
  gap?: string;
  rows: T[];
}

const at = (key: string) => Number(key.slice(0, 4)) * 12 + Number(key.slice(5, 7)) - 1;
const monthName = (index: number, year: boolean) => `${MONTHS[index % 12]}${year ? ` ${Math.floor(index / 12)}` : ""}`;

/** Consecutive rows of one month under one heading, keeping the rows' order. Undated and year-only rows stand apart. */
export function monthGroups<T extends Placed>(rows: T[]): MonthGroup<T>[] {
  const out: MonthGroup<T>[] = [];
  let previous: string | undefined;
  for (const row of rows) {
    const key = !row.dated || !row.date_start ? "none" : row.precision === "year" ? row.date_start.slice(0, 4) : row.date_start.slice(0, 7);
    const last = out[out.length - 1];
    if (last?.key === key) {
      last.rows.push(row);
      continue;
    }
    const group: MonthGroup<T> = {
      key, rows: [row],
      title: key === "none" ? "No date" : key.length === 4 ? `${key}, month not known` : monthName(at(key), true),
    };
    if (key.length === 7) {
      if (previous && at(key) - at(previous) > 1) {
        const [first, end] = [at(previous) + 1, at(key) - 1];
        const sameYear = Math.floor(first / 12) === Math.floor(at(key) / 12);
        group.gap = first === end ? `Nothing recorded in ${monthName(first, !sameYear)}`
          : `Nothing recorded from ${monthName(first, !sameYear)} to ${monthName(end, true)}`;
      }
      previous = key;
    }
    out.push(group);
  }
  return out;
}
