import type { ChronEvent } from "../chronology/types";

export function passageEvents(events: ChronEvent[], code: string, anchors: ReadonlySet<number>) {
  const cited = (source?: { anchor_id?: number } | null) =>
    source?.anchor_id !== undefined && anchors.has(source.anchor_id);

  return events.filter((event) => event.cases.includes(code) && (
    event.accounts.some((account) => account.visible_in.includes(code) && cited(account.source)) ||
    event.relations.some((relation) =>
      relation.review_status === "reviewed" && relation.visible_in.includes(code) &&
      relation.sources.some(cited)
    )
  ));
}
