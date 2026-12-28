import { Checkbox } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { mentionSourceUrl } from "./MentionReview";
import { mentionLocation, segmentLabel, statusLabel, type MentionRowData, type MentionStatus } from "./mentionsModel";

export function MentionState({ status }: { status: MentionStatus }) {
  const tone = status === "decided" ? "ok" : status === "changed" || status === "unread" ? "warn" : "neutral";
  return <StatusChip tone={tone}>{statusLabel(status)}</StatusChip>;
}

/** "2024-05-08" in the chosen date style; a month or a day without a year stays as it was read. */
export function readingLabel(reading: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(reading) ? formatDate(reading) : reading;
}

/** Who or which date a match stands for so far. */
function reading(r: MentionRowData) {
  if (r.kind === "date") {
    if (r.decision?.reading) return readingLabel(r.decision.reading);
    return r.readings.length > 1 ? `${r.readings.length} readings` : readingLabel(r.readings[0] ?? "");
  }
  if (r.kind === "name") {
    if (r.decision?.person) return r.decision.person.name;
    if (r.candidates.length === 1) return r.candidates[0].name;
    if (r.candidates.length > 1) return `${r.candidates.length} possible`;
    return "No one offered";
  }
  return "";
}

/** The matches of a scan. Arrow keys on a match move to the next one. */
export function MentionTable({ code, rows, selected, eligible, picked, narrow, onPick, onOpen }: {
  code: string;
  rows: MentionRowData[];
  selected?: number;
  /** Matches that can be decided together (one person's group). */
  eligible: number[];
  picked: number[];
  narrow: boolean;
  onPick: (id: number, on: boolean) => void;
  onOpen: (id: number, replace?: boolean) => void;
}) {
  const ticks = eligible.length > 0;
  return <table className="di-ledger" aria-label="Names and dates found">
    <thead><tr>
      {ticks && <th className="di-check"><span className="sr-only">Select</span></th>}
      <th>As written</th><th>Read as</th><th>Source</th><th>Status</th>
    </tr></thead>
    <tbody>{rows.map((r, index) => {
      const seg = segmentLabel(r.segment);
      return <tr key={r.id} className={r.id === selected ? "is-selected" : undefined} onClick={() => onOpen(r.id)}>
        {ticks && <td className="di-check" onClick={(event) => event.stopPropagation()}>
          {eligible.includes(r.id) && <Checkbox checked={picked.includes(r.id)}
            aria-label={`Select match ${r.written} at ${r.source.label} ${mentionLocation(r.source)}`}
            onChange={(e) => onPick(r.id, e.target.checked)} />}
        </td>}
        <td data-label="As written">
          <button type="button" className="di-open" id={`mention-row-${r.id}`} aria-current={r.id === selected || undefined}
            onClick={(event) => { event.stopPropagation(); onOpen(r.id); }}
            onKeyDown={(event) => {
              if (narrow || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
              const next = rows[index + (event.key === "ArrowDown" ? 1 : -1)];
              if (!next) return;
              event.preventDefault();
              document.getElementById(`mention-row-${next.id}`)?.focus();
              onOpen(next.id, true);
            }}>{r.kind === "unread" ? `Not read · ${mentionLocation(r.source)}` : r.written || "Review match"}</button>
          {r.kind !== "unread" && r.snippet.text && <small className="di-context">{r.snippet.before}{r.snippet.text}{r.snippet.after}</small>}
        </td>
        <td data-label="Read as">{reading(r)}</td>
        <td data-label="Source"><RefLink to={mentionSourceUrl(code, r)}>{r.source.label}</RefLink>
          <small>{mentionLocation(r.source)}{seg && ` · ${seg}`}</small></td>
        <td data-label="Status"><MentionState status={r.status} /></td>
      </tr>;
    })}</tbody>
  </table>;
}
