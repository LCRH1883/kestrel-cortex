export type CsvDate = { precision: "day" | "month" | "year" | "unknown"; dateStart: string };

/** Only propose a date when the mapped cell names an unambiguous calendar period. */
export function csvEventDate(raw: string): CsvDate {
  const match = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$/.exec(raw.trim());
  if (match && match[1] !== "0000") {
    const dateStart = `${match[1]}-${match[2] || "01"}-${match[3] || "01"}`;
    const date = new Date(dateStart + "T00:00:00Z");
    if (Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === dateStart) {
      return { precision: match[3] ? "day" : match[2] ? "month" : "year", dateStart };
    }
  }
  return { precision: "unknown", dateStart: "" };
}
