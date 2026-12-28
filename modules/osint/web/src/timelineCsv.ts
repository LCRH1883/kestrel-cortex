import { api } from "@caseorg/api-client/http";
import { datasetsPath, type DatasetPage } from "./importData";
import { csvEventDate } from "./timelineCsvDate";

export async function loadTimelineRecord(id: number, datasetId: number, row: number, signal?: AbortSignal) {
  const { dataset, rows } = await api<DatasetPage>(`${datasetsPath(id)}/${datasetId}?row=${row}`, { signal });
  const record = rows.find(r => r.number === row);
  if (!record || dataset.id !== datasetId) throw new Error("This public record is unavailable.");
  const sourceDate = record.date ?? "";
  const dateColumn = dataset.mapping.date;
  const column = dateColumn !== null && sourceDate.trim() ? ` · column ${dateColumn + 1} (${dataset.columns[dateColumn]})` : "";
  return { title: record.label.trim() || `Record ${row}`, sourceDate, ...csvEventDate(sourceDate),
    filename: dataset.filename, edition: dataset.edition, locator: `Edition ${dataset.edition} · CSV record ${row}${column}` };
}
