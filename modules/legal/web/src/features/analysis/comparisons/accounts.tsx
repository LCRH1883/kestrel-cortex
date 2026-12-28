import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { formatDate } from "@caseorg/ui/time/zoneTime";

export type Source = { label: string; version: number; page_start: number | null; anchor_id: number; where: string };

/** Someone's recorded account of an event, with the passage it rests on. */
export type Account = {
  id: number;
  event_id: number;
  event: string;
  event_date: string;
  party: string;
  attribution: string;
  kind: string;
  statement_date: string | null;
  source: Source | null;
  quote?: string;
  /** The quote's fingerprint: an answer is refused when the words changed since they were read. */
  quote_hash?: string;
  recipients?: string[];
  binder?: { id: number; leaf: number; label: string }[];
};

export const saidOn = (a: Account) => (a.statement_date ? formatDate(a.statement_date) : "Date unknown");
export const eventDate = (a: Account) => dateText(a.event_date) || "Date unknown";
export const speaker = (a: Account) => a.party || "Speaker unknown";

export function SourceLink({ code, source }: { code: string; source: Source }) {
  return (
    <span className="cmp-source" title={`Version ${source.version}`}>
      <RefLink to={`/c/${code}/read/${encodeURIComponent(source.label)}?v=${source.version}&page=${source.page_start ?? 1}&anchor=${source.anchor_id}`}>
        <span className="id">{source.label}</span>
      </RefLink>{" "}
      {source.where}{source.version > 1 && ` · version ${source.version}`}
    </span>
  );
}

/** One line that tells accounts apart in a list of choices. */
export const choiceLabel = (a: Account) =>
  [a.party, a.event, a.attribution, a.statement_date && formatDate(a.statement_date), a.source?.label, a.source?.where].filter(Boolean).join(" · ");
