import { InfoCircleOutlined } from "@caseorg/ui/icons";
import { Button, InputNumber } from "antd";
import { useEffect, useId, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { plural, utc } from "../format";
import { offsetText, type CompareResult } from "./compareApi";

/** What the comparison rests on: the two copies, the runs one of them lacks, and the clocks. */
export function CompareSummary({ d, tolerance, onChange, saved }: {
  d: CompareResult;
  tolerance: number;
  onChange: (p: Record<string, number | null>) => void;
  /** A saved comparison: when, by whom and its note; its clock settings stay as they were. */
  saved?: { created_at?: string; created_by?: string; note?: string };
}) {
  const gaps = d.summary.runs.filter((r) => r.status === "only_a" || r.status === "only_b");
  return <>
    <PanelSection title="The two copies">
      <ul className="cmp-runs">
        <li>A: {d.a.title || d.a.label}, {plural(d.a.messages, "message")}</li>
        <li>B: {d.b.title || d.b.label}, {plural(d.b.messages, "message")}</li>
        <li className="muted">Comparison {d.version}</li>
      </ul>
    </PanelSection>
    {gaps.length > 0 && (
      <PanelSection title="Missing runs" count={gaps.length}>
        <ul className="cmp-runs">
          {gaps.map((r, i) => (
            <li key={i}>
              {plural(r.count, "message")} only in {r.status === "only_a" ? "A" : "B"} (
              {r.from === r.to ? `message ${r.from}` : `messages ${r.from}–${r.to}`}),{" "}
              {r.middle ? "between matched messages" : "at an edge"}
            </li>
          ))}
        </ul>
      </PanelSection>
    )}
    {saved ? (
      <PanelSection title="Saved comparison">
        <p>
          Saved {utc(saved.created_at)}{saved.created_by ? ` by ${saved.created_by}` : ""}. Offset{" "}
          <b>{offsetText(d.settings.offset_seconds)}</b>, same time within {d.settings.tolerance_seconds} s.
          The rows are as they were found then.
        </p>
        {saved.note && <p>{saved.note}</p>}
      </PanelSection>
    ) : <OffsetSection d={d} tolerance={tolerance} onChange={onChange} />}
    <p className="cmp-note"><InfoCircleOutlined /> A difference is not proof of tampering. One phone may hold an edited or older copy.</p>
  </>;
}

function OffsetSection({ d, tolerance, onChange }: {
  d: CompareResult;
  tolerance: number;
  onChange: (p: Record<string, number | null>) => void;
}) {
  const fid = useId();
  const e = d.estimate;
  const s = d.settings;
  const [minutes, setMinutes] = useState<number | null>(Math.round(s.offset_seconds / 60));
  useEffect(() => setMinutes(Math.round(s.offset_seconds / 60)), [s.offset_seconds]);
  return (
    <PanelSection title="Clocks">
      <div className="chat-form cmp-form">
        <p className="chat-small">
          {e.pairs === 0
            ? "No message is long and unique enough on both sides to propose an offset."
            : `Proposed: B's clock is ${offsetText(e.offset_seconds)} from A's (${e.support} of ${e.pairs} unique messages agree${e.confident ? "" : "; not a clear answer"}).`}
        </p>
        <p className="chat-small">
          Using: <b>{offsetText(s.offset_seconds)}</b> ({s.offset_from === "estimate" ? "the proposal" : "set by you"}).
        </p>
        <label htmlFor={`${fid}-off`}>Offset in minutes (B minus A)</label>
        <InputNumber id={`${fid}-off`} value={minutes} onChange={(v) => setMinutes(v)} style={{ width: "100%" }} />
        <label htmlFor={`${fid}-tol`}>Same time within (seconds)</label>
        <InputNumber
          id={`${fid}-tol`}
          min={0}
          max={86400}
          value={tolerance}
          onChange={(v) => onChange({ tolerance: v ?? 120 })}
          style={{ width: "100%" }}
        />
        <div className="cmp-buttons">
          <Button size="small" onClick={() => onChange({ offset: minutes == null ? null : minutes * 60 })}>
            Use this offset
          </Button>
          {s.offset_from === "given" && (
            <Button size="small" type="link" onClick={() => onChange({ offset: null })}>
              Back to the proposal
            </Button>
          )}
        </div>
      </div>
    </PanelSection>
  );
}
