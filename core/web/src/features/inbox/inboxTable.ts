import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { kindLabel } from "../evidence/kinds";
import type { InboxRow } from "./types";

const SERVER_COLUMNS = ["from", "sent", "subject", "label", "added"] as const;
const LOCAL_COLUMNS = ["kind", "status", "proceedings", "flags"] as const;
type LocalColumn = (typeof LOCAL_COLUMNS)[number];
type SortColumn = (typeof SERVER_COLUMNS)[number] | LocalColumn;

export const inboxSortLabels: Record<SortColumn, string> = {
  sent: "Sent", from: "From", subject: "Subject", label: "Label", kind: "Kind",
  proceedings: "Cases", flags: "Flags", added: "Added", status: "Status",
};

export function inboxSort(value: string | null): { column: SortColumn; descending: boolean; server: string } {
  const column = value?.replace(/^-/, "");
  const serverColumn = SERVER_COLUMNS.find((key) => key === column);
  const localColumn = LOCAL_COLUMNS.find((key) => key === column);
  const descending = value?.startsWith("-") ?? false;
  if (serverColumn) return { column: serverColumn, descending, server: `${descending ? "-" : ""}${serverColumn}` };
  if (localColumn) return { column: localColumn, descending, server: "-sent" };
  return { column: "sent", descending: true, server: "-sent" };
}

function proceedingsFor(row: InboxRow) {
  return [...new Set(row.proceedings.filter((grant) => grant.status === "approved").map((grant) => grant.code))].sort();
}

const textByColumn: Record<LocalColumn, (row: InboxRow) => string> = {
  kind: (row) => kindLabel(row.kind),
  status: (row) => row.status_label,
  proceedings: (row) => proceedingsFor(row).join(", ") || "None yet",
  flags: (row) => row.flags.map((flag) => flag.label).join(", "),
};

const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });

export function sortInboxRows(rows: InboxRow[], column: SortColumn, descending: boolean) {
  const localColumn = LOCAL_COLUMNS.find((key) => key === column);
  if (!localColumn) return rows;
  const text = textByColumn[localColumn];
  const direction = descending ? -1 : 1;
  return [...rows].sort((left, right) => direction * collator.compare(text(left), text(right)));
}

export function searchInboxRows(rows: InboxRow[], search: string) {
  const terms = search.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  if (!terms.length) return rows;
  return rows.filter((row) => {
    const text = [
      row.label, row.title, row.original_filename, row.received_from,
      row.sender_name, row.sender_address, row.direction === "outgoing" ? "sent" : "",
      row.has_attachments ? "attachment attachments" : "",
      row.kind, row.status, row.processing?.status_label, row.processing?.status,
      row.sent_at, row.created_at, formatDateTime(row.sent_at), formatDateTime(row.created_at),
      ...LOCAL_COLUMNS.map((column) => textByColumn[column](row)),
      ...row.flags.map((flag) => flag.code),
    ].join(" ").toLocaleLowerCase();
    return terms.every((term) => text.includes(term));
  });
}
