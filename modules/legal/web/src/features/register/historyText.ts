import { formatDate } from "@caseorg/ui/time/zoneTime.ts";
import type { HistoryStep, HistoryWhere, PleadingHistory } from "./historyTypes";

/** The history of one court document, opened at a paragraph, a version or a date (at most one is used). */
export function pleadingHistoryUrl(code: string, familyId: number, at: HistoryWhere = {}): string {
  const query = new URLSearchParams({ history: "1" });
  if (at.paragraph) query.set("paragraph", String(at.paragraph));
  else if (at.version) query.set("version", String(at.version));
  else if (at.on) query.set("on", at.on);
  return `/c/${code}/documents/${familyId}?${query}`;
}

const positive = (raw: string | null) => (raw && /^[1-9]\d*$/.test(raw) ? Number(raw) : undefined);

export function readHistoryWhere(params: URLSearchParams): HistoryWhere {
  return { paragraph: positive(params.get("paragraph")), version: positive(params.get("version")),
    on: params.get("on") ?? undefined };
}

const VERBS: Record<string, string> = {
  renumbered: "renumbered to", changed: "reworded as", split: "split into", merged: "joined into",
  put_back: "put back as", uncertain: "may have become",
};

/** "v2 (5 Mar 2024): joined into ¶ 2"; one line per version, with split pieces gathered. "" steps are left out. */
export function stepLines(steps: HistoryStep[]): string[] {
  const lines = new Map<string, { lead: string; to: string[]; unchecked: boolean }>();
  for (const step of steps) {
    if (step.kind === "unchanged") continue;
    const lead = `v${step.to_version_number}${step.to_date ? ` (${formatDate(step.to_date)})` : ""}: ${
      step.kind === "removed" ? `${step.from_locator} taken out`
        : step.kind === "not_available" ? `what became of ${step.from_locator} can't be shown in this case`
          : `${step.from_locator} ${VERBS[step.kind] ?? "became"}`}`;
    const line = lines.get(lead) ?? { lead, to: [], unchecked: false };
    if (step.to_locator && !line.to.includes(step.to_locator)) line.to.push(step.to_locator);
    line.unchecked ||= !step.checked;
    lines.set(lead, line);
  }
  return [...lines.values()].map(({ lead, to, unchecked }) =>
    `${lead}${to.length ? ` ${to.join(", ")}` : ""}${unchecked ? " · worked out from the wording" : ""}`);
}

const COUNT_WORDS: [string, string][] = [
  ["unchanged", "unchanged"], ["renumbered", "renumbered"], ["changed", "reworded"], ["split", "split"],
  ["merged", "joined"], ["removed", "taken out"], ["put_back", "taken out and put back"], ["uncertain", "unclear"],
  ["not_available", "can't be shown"], ["added", "added since"],
];

export const countLine = (counts: PleadingHistory["counts"]) =>
  COUNT_WORDS.filter(([key]) => counts[key]).map(([key, word]) => `${counts[key]} ${word}`).join(" · ");

/** "v2 · Amended Notice · 5 Mar 2024 · Replaced by a newer version" */
export const versionLine = (v: PleadingHistory["versions"][number]) =>
  [`v${v.version_number}`, v.title, formatDate(v.date, "undated"), v.standing_label].join(" · ");
