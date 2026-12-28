import type { Audience, CheckedPassage, ExportCheckResult } from "./types";

const UNITS: Record<ExportCheckResult["included"]["unit"], [string, string]> = {
  event: ["event", "events"],
  proposition: ["proposition", "propositions"],
  step: ["reasoning step", "reasoning steps"],
  argument: ["argument", "arguments"],
};

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function includedLine({ unit, count }: ExportCheckResult["included"]): string {
  return count === 0 ? `No ${UNITS[unit][1]} will be included` : `${plural(count, ...UNITS[unit])} will be included`;
}

export const sourcesLine = (n: number) => (n === 0 ? "No passages are cited." : `${plural(n, "passage")} cited.`);

export const leftOutLine = (n: number) => `${plural(n, "record")} will be left out`;

export function leftOutText(n: number, audience: Audience): string {
  const they = n === 1 ? "It rests" : "They rest";
  const cleared = audience === "shareable" ? "not cleared for sharing" : "you may not use here";
  return `${they} on a source ${cleared}, or on something else that is left out. The files will not say so.`;
}

export const noPlaceLine = (n: number) => `${plural(n, "passage")} ${n === 1 ? "has" : "have"} no place in the binder edition`;

export const noPlaceText = (n: number) =>
  `${n === 1 ? "It is" : "They are"} cited by evidence number, without a volume, tab or leaf.`;

export const toCheckLine = (n: number) => `${plural(n, "passage")} to check`;

/** "The text of EV-0044 was read again after it was cited." Up to three files by number. */
export function toCheckText(rows: CheckedPassage[]): string {
  const labels = [...new Set(rows.map((r) => r.label))];
  const named = labels.length === 1 ? labels[0]
    : labels.length <= 3 ? `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}` : `${labels.length} files`;
  return `The text of ${named} was read again after it was cited.`;
}
