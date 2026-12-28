/** Text kept from an AI inside a record, a draft or a message (server: ai/services/left_out_text.py). */

/** Stands in a translation where a part was not given to the AI. The same words as on the server. */
export const UNTRANSLATED = "[Not translated: this part is addressed to an AI. Read the original.]";

/** Names of records in a value that came with a result; anything else is ignored. */
export const leftOutRecords = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === "string" && v.trim() !== "") : [];

export const recordsWords = (records: string[]) =>
  `Text addressed to an AI was left out of ${records.length === 1 ? "this record" : "these records"} and not given to the AI:`;

/** For a person who may not see which documents they are. */
export const SOME_LEFT_OUT = "This is not complete. Some text that may matter here is addressed to an AI, so it was left out and could not be used.";

/** A translation as its texts, with null where the marker stands. */
export function markedParts(text: string): (string | null)[] {
  return text.split(UNTRANSLATED).flatMap((part, i) => (i ? [null, part] : [part])).filter((p) => p === null || p !== "");
}
