import { Tooltip } from "antd";
import { useMemo, type MouseEvent } from "react";
import { buildAxis, dayAt, yOf, type AxisPart } from "./densityAxis";
import { utcDate } from "../format";
import type { DensityResponse } from "./types";

const DAY = 86400000;
const YEAR = 365.25 * DAY;
/** "15 Sep 1998 to 31 Aug 2022 (24 years)". */
const spanWords = (p: AxisPart) => {
  const len = p.to - p.from + DAY;
  const words = len >= 2 * YEAR ? `${Math.round(len / YEAR)} years` : len >= 60 * DAY ? `${Math.round(len / (30.44 * DAY))} months`
    : `${Math.round(len / DAY)} days`;
  return `${utcDate(dayOf(p.from))} to ${utcDate(dayOf(p.to))} (${words})`;
};
const dayMs = (day: string) => Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);

/**
 * Messages per day per chat, top (first day) to bottom (last day), one lane per column in column
 * order. A long stretch with no messages in any chat is shortened to a dashed break (densityAxis.ts). Bar length is the count (square-root scale). A click jumps to that day. The day at the
 * top of the view is an outlined box with a pointer, not a filled bar, so it never reads as data.
 */
export function DensityStrip({
  data,
  lanes,
  currentDay,
  onDay,
}: {
  data?: DensityResponse;
  lanes: number;
  currentDay?: string;
  onDay: (day: string) => void;
}) {
  const model = useMemo(() => {
    const buckets = data?.buckets ?? [];
    if (!buckets.length) return null;
    const first = dayMs(buckets[0].start);
    const axis = buildAxis(buckets.map((b) => dayMs(b.start)));
    const max = Math.max(1, ...buckets.flatMap((b) => b.counts));
    return { buckets, first, axis, max };
  }, [data]);

  if (!model || lanes < 1) return <div className="ctl-density" aria-hidden />;
  const { buckets, first, axis, max } = model;
  const days = axis.units;
  const W = 10 * lanes;
  const at = (ms: number) => yOf(axis, ms);
  const current = currentDay ? at(dayMs(currentDay)) : null;
  const lastDay = buckets[buckets.length - 1].start.slice(0, 10);
  const breaks = axis.parts.filter((p) => p.kind === "break");
  // A day's bar leaves a small gap below it, so neighbouring days stay apart when there are few.
  const barH = days > 60 ? 1 : 0.8;

  const pick = (e: MouseEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const y = Math.min(days - 0.001, Math.max(0, ((e.clientY - box.top) / box.height) * days));
    const day = dayAt(axis, y);
    if (day != null) onDay(dayOf(day));
  };

  const legend = (
    <div className="chat-tip">
      <div>
        <b>Messages per day</b>, {utcDate(dayOf(first))} (top) to {utcDate(lastDay)} (bottom).
      </div>
      <div>Grey bars: one lane per chat, in column order (1–{lanes}); longer bar, more messages.</div>
      {breaks.length > 0 && (
        <div>Dashed lines: a long stretch with no messages in any chat, shortened ({breaks.map(spanWords).join("; ")}).</div>
      )}
      <div>Outlined box: the day at the top of the view.</div>
      <div>Click a day to go there.</div>
    </div>
  );

  return (
    <Tooltip title={legend} placement="left" mouseEnterDelay={0.3}>
      <div className="ctl-density">
        <div className="ctl-density-lanes" aria-hidden>
          {Array.from({ length: lanes }, (_, i) => (
            <span key={i}>{i + 1}</span>
          ))}
        </div>
        <div className="ctl-density-plot" onClick={pick}>
          <svg
            role="img"
            aria-label={`Messages per day in each chat, ${utcDate(dayOf(first))} to ${utcDate(lastDay)}, one lane per chat in column order. Click to jump to a day; Go to date does the same from the keyboard.`}
            viewBox={`0 0 ${W} ${days}`}
            preserveAspectRatio="none"
          >
            {Array.from({ length: lanes - 1 }, (_, i) => (
              <line key={`l${i}`} className="ctl-density-lane" x1={(i + 1) * 10} x2={(i + 1) * 10} y1={0} y2={days} />
            ))}
            {breaks.map((p) => (
              <g key={`b${p.from}`} className="ctl-density-break">
                <rect x={0} y={p.y} width={W} height={p.units} />
                <line x1={0} x2={W} y1={p.y + p.units * 0.3} y2={p.y + p.units * 0.3} />
                <line x1={0} x2={W} y1={p.y + p.units * 0.7} y2={p.y + p.units * 0.7} />
                <title>{`No messages in any chat: ${spanWords(p)}`}</title>
              </g>
            ))}
            {buckets.map((b) =>
              b.counts.map((n, c) =>
                n ? (
                  <rect
                    key={`${b.start}:${c}`}
                    className="ctl-density-bar"
                    x={c * 10 + 1}
                    y={at(dayMs(b.start))}
                    width={Math.max(1, 8 * Math.sqrt(n / max))}
                    height={barH}
                  >
                    <title>{`${utcDate(b.start)}, chat ${c + 1}: ${n} message${n === 1 ? "" : "s"}`}</title>
                  </rect>
                ) : null,
              ),
            )}
          </svg>
          {current != null && current >= 0 && current < days && (
            <span
              className="ctl-density-now"
              style={{ top: `${(current / days) * 100}%`, height: `max(6px, ${100 / days}%)` }}
              aria-label={`Day at the top of the view: ${utcDate(currentDay)}`}
              role="img"
            >
              <span className="ctl-density-pointer" aria-hidden />
            </span>
          )}
        </div>
      </div>
    </Tooltip>
  );
}
