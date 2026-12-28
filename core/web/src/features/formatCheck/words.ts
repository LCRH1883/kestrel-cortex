/** Plain words for a format report (core/caseorg_core/extraction/format_report.py). The report holds only codes and numbers. */

export interface Place { page?: number; sheet?: number; row?: number }
export interface FormatReport {
  version: number;
  layout: string;
  unit: "rows" | "lines" | "messages";
  problem: string;
  total: number;
  read: number;
  skipped: number;
  skipped_rows: { reason: string; count: number; places: Place[] }[];
  not_understood: { field: string; reason: string; count: number; places: Place[] }[];
  columns: string[];
  date_order: "" | "ymd" | "dmy" | "mdy";
  notes: string[];
}

const PROBLEMS: Record<string, string> = {
  not_supported: "This type of file cannot be read here.",
  old_excel: "Old Excel files (.xls) cannot be read. Save the file as .xlsx or .csv and check it again.",
  too_large: "This file is over 50 MB, too large to check.",
  unreadable: "This file could not be read. It may be damaged.",
  locked: "This PDF is locked. Ask for an unlocked copy.",
  scanned: "This PDF is a scan. Import it so its text can be read first.",
  no_headings: "No heading row with a date and an amount was found. After import, choose the columns in Adjust layout.",
  no_rows: "Nothing to import was found in this file.",
  not_recognised: "This chat format was not recognised.",
  no_chat_in_zip: "No chat text file could be read in this ZIP.",
  took_too_long: "Reading this file took too long.",
};

const SKIPPED: Record<string, string> = {
  heading: "Heading row",
  repeated_heading: "Heading row repeated",
  before_heading: "Above the heading row",
  no_headings_yet: "Above the first heading row",
  no_date_or_amount: "No date or no amount",
  wrapped_text: "Continues the description above",
  outside_table: "Text outside the table",
  blank: "Blank row",
  hidden: "Hidden in the workbook",
  page_scanned: "Scanned page, not read",
  page_not_checked: "Page not checked",
  file_heading: "File heading or date line",
  not_recognised: "Not recognised",
  no_sender: "Message with no sender",
};

const FIELDS: Record<string, string> = {
  date: "Date", amount: "Amount", direction: "Money in or out", currency: "Currency", message: "Message",
};

const REASONS: Record<string, string> = {
  missing: "missing",
  two_digit_year: "the year has only two digits",
  day_month_unclear: "day and month cannot be told apart",
  not_a_date: "not a date this app knows",
  decimal_comma: "written with a decimal comma",
  not_a_number: "not a number this app knows",
  both_columns: "money in and money out are both filled",
  too_many_columns: "more columns than headings",
  formula: "a formula, not a number",
  zero: "zero",
  sign_only: "the file does not say what plus and minus mean",
  conflict: "the file says two different things",
  not_stated: "not stated in the file",
  joined_to_message_above: "looks like a new message but was joined to the one above",
  clock_change: "falls in a clock change",
};

const NOTES: Record<string, string> = {
  count_differs: "The file states a different number of messages.",
  time_backwards: "Some messages are earlier than the one above them.",
  other_chats_in_zip: "The ZIP holds other text files. Only one was checked.",
  first_pages_only: "Only the first 40 pages were checked.",
  hidden_sheets: "The workbook has hidden sheets. They were not read.",
};

const LAYOUTS: Record<string, string> = {
  csv: "CSV statement", xlsx: "Excel statement", pdf: "PDF statement",
  "whatsapp-android": "WhatsApp (Android)", "whatsapp-android-nocomma": "WhatsApp (Android, no comma after the date)",
  "whatsapp-ios": "WhatsApp (iPhone)", "whatsapp-ios-nocomma": "WhatsApp (iPhone, no comma after the date)",
  "sms-exporter": "SMS Exporter (Android)", "kakao-en": "KakaoTalk (computer, English)",
  "kakao-ko": "KakaoTalk (computer, Korean)", "kakao-mobile-en": "KakaoTalk (phone, English)",
  "kakao-mobile-ko": "KakaoTalk (phone, Korean)", "teams-purview": "Microsoft Teams (Purview)",
};

const ORDERS = { ymd: "year, month, day", dmy: "day, month, year", mdy: "month, day, year" };
const SHOWN = 12;

const number = (n: number) => n.toLocaleString("en-CA");

/** "rows 3, 8 and 20 more": where to look, by number only. */
export function placeWords(places: Place[], count: number, unit: FormatReport["unit"]): string {
  if (!places.length) return "";
  const shown = places.slice(0, SHOWN).map((p) => [
    p.page && `page ${p.page}`, p.sheet && `sheet ${p.sheet}`,
    p.row !== undefined && (p.page || p.sheet ? `row ${p.row}` : String(p.row)),
  ].filter(Boolean).join(" "));
  const more = count > shown.length ? ` and ${number(count - shown.length)} more` : "";
  const plain = !places[0].page && !places[0].sheet;
  const noun = unit === "rows" ? "row" : "line";
  return `${plain ? `${noun}${count === 1 ? "" : "s"} ` : ""}${shown.join(", ")}${more}`;
}

export interface ReportLine { label: string; count: number; where: string }

export function reportWords(report: FormatReport) {
  const line = (label: string, r: { count: number; places: Place[] }): ReportLine =>
    ({ label, count: r.count, where: placeWords(r.places, r.count, report.unit) });
  const notes = report.notes.filter((n) => n in NOTES).map((n) => NOTES[n]);
  if (report.notes.includes("date_order_from_file") && report.date_order) {
    notes.unshift(`Dates read as ${ORDERS[report.date_order]}. After import, choose this date order in Adjust layout.`);
  }
  return {
    layout: LAYOUTS[report.layout] ?? "",
    problem: report.problem ? PROBLEMS[report.problem] ?? "This file could not be checked." : "",
    summary: `${number(report.read)} of ${number(report.total)} ${report.unit} read, ${number(report.skipped)} skipped`,
    skipped: report.skipped_rows.map((r) => line(SKIPPED[r.reason] ?? "Other", r)),
    unclear: report.not_understood.map((r) => line(`${FIELDS[r.field] ?? "Other"}: ${REASONS[r.reason] ?? "not understood"}`, r)),
    notes,
  };
}

/** The same report as plain text, for sending to someone who should not see the file. */
export function reportText(report: FormatReport): string {
  const words = reportWords(report);
  const list = (title: string, lines: ReportLine[]) => lines.length
    ? ["", title, ...lines.map((l) => `- ${l.label}: ${number(l.count)}${l.where ? ` (${l.where})` : ""}`)] : [];
  return [
    `Format check${words.layout ? `: ${words.layout}` : ""}`,
    ...(words.problem ? [words.problem] : []),
    words.summary,
    ...(report.columns.length ? [`Columns: ${report.columns.join(", ").replace(/_/g, " ")}`] : []),
    ...list("Skipped", words.skipped),
    ...list("Not understood", words.unclear),
    ...(words.notes.length ? ["", ...words.notes] : []),
  ].join("\n");
}
