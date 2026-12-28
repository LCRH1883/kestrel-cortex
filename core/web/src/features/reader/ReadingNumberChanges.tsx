import type { ReviewMark } from "./PdfReviewSource";
import { Button } from "antd";
import { useMemo } from "react";
import { reviewLinePairs, readingNegations, readingNumbers, readingGaps, type Reading, type Rereads } from "./readingNumbers";

export function ReadingNumberChanges({ stored, proposed, edits, rereads, jump, locate, disabled }: {
  stored: Reading;
  proposed: Reading;
  locate: (mark: ReviewMark) => void;
  edits: Record<number, string>;
  rereads: Rereads;
  jump: (index: number) => void;
  disabled: boolean;
}) {
  const pairs = useMemo(() => reviewLinePairs(stored, proposed), [stored, proposed]);
  const changes = useMemo(() => readingNumbers(stored, proposed, edits, rereads, pairs), [stored, proposed, edits, rereads, pairs]);
  const negatives = useMemo(() => readingNegations(stored, proposed, edits, rereads, pairs), [stored, proposed, edits, rereads, pairs]);
  const gaps = useMemo(() => readingGaps(stored, proposed, edits, pairs), [stored, proposed, edits, pairs]);
  const count = gaps.proposedOnly.length;
  return <>
    <Gaps gaps={gaps.negatives} kind="negative wording" locate={locate} disabled={disabled} />
    <Gaps gaps={gaps.numbers} kind="numbers" locate={locate} disabled={disabled} />
    {count > 0 && <details className="reader-number-changes">
      <summary>Check unmatched text on {count} proposed {count === 1 ? "line" : "lines"}</summary>
      <p>These numbers or negative words had no match nearby in the stored reading.
        Check the scan. The earlier reading may have missed them.</p>
      <ul>
        {gaps.proposedOnly.map(({ index, labels }) => (
          <li key={index}>
            <Button size="small" disabled={disabled} onClick={() => jump(index)}>Go to line {index + 1}</Button>
            <strong>{labels.join(" · ")}</strong>
          </li>
        ))}
      </ul>
    </details>}
    <Differences changes={changes} title="Numbers differ" empty="No numbers" jump={jump} disabled={disabled} />
    <Differences changes={negatives} title="Check negative wording" empty="No negative term detected"
      jump={jump} disabled={disabled} />
  </>;
}

function Gaps({ gaps, kind, locate, disabled }: {
  gaps: ReturnType<typeof readingGaps>["numbers"];
  kind: "numbers" | "negative wording";
  locate: (mark: ReviewMark) => void;
  disabled: boolean;
}) {
  if (!gaps.length) return null;
  return <details className="reader-number-changes">
    <summary>Check {gaps.length} stored {gaps.length === 1 ? "line" : "lines"} for {kind === "numbers"
      ? "changed or missing numbers and units" : "missing negative wording"}</summary>
    <p>These entries could not be matched near their original positions.
      {kind === "numbers" && " Check the order, signs and units even if the digits look right."}
      {" "}A skipped line or formatting change can also cause this warning.</p>
    <ul>
      {gaps.map(({ start, value, box }) => (
        <li key={start}>
          <Button size="small" disabled={disabled} onClick={() => locate({
            id: `stored-${kind}-${start}`, box, label: `Stored ${kind} · ${value}`,
          })}>Locate on scan</Button>
          <strong>{value}</strong>
        </li>
      ))}
    </ul>
  </details>;
}

function Differences({ changes, title, empty, jump, disabled }: {
  changes: ReturnType<typeof readingNumbers>;
  title: string;
  empty: string;
  jump: (index: number) => void;
  disabled: boolean;
}) {
  if (!changes.length) return null;
  return <details className="reader-number-changes">
    <summary>{title} on {changes.length} {changes.length === 1 ? "line" : "lines"}</summary>
    <p>Check each difference against the scan.
      {changes.some(row => row.differences.some(d => d.source === "Stored nearby")) &&
        " “Stored nearby” means the line shifted slightly. Verify that it is the same line."}
    </p>
    <ul>
      {changes.map(({ index, current, differences }) => (
        <li key={index}>
          <Button size="small" disabled={disabled} onClick={() => jump(index)}>Go to line {index + 1}</Button>
          <span>Proposed · <strong>{current || empty}</strong></span>
          {differences.map(({ source, value }) => (
            <span key={source}>{source} · {value || empty}</span>
          ))}
        </li>
      ))}
    </ul>
  </details>;
}
