import { Tooltip } from "antd";
import { useMemo, type MouseEvent } from "react";
import type { DensityResponse } from "./types";

const DAY = 86400000;
const dayMs = (day: string) => Date.parse(`${day.slice(0, 10)}T00:00:00Z`);
const dayOf = (ms: number) => new Date(ms).toISOString().slice(0, 10);

/**
 * Messages per day per chat, top (first day) to bottom (last day), one lane per column in column
 * order. Bar length is the count (square-root scale). A click jumps to that day. The day at the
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
    const last = dayMs(buckets[buckets.length - 1].start);
    const days = Math.round((last - first) / DAY) + 1;
    const max = Math.max(1, ...buckets.flatMap((b) => b.counts));
    return { buckets, first, days, max };
  }, [data]);

  if (!model || lanes < 1) return <div className="ctl-density" aria-hidden />;
  const { buckets, first, days, max } = model;
  const W = 10 * lanes;
  const at = (ms: number) => Math.round((ms - first) / DAY);
  const current = currentDay ? at(dayMs(currentDay)) : null;
  const lastDay = buckets[buckets.length - 1].start.slice(0, 10);
  // A day's bar leaves a small gap below it, so neighbouring days stay apart when there are few.
  const barH = days > 60 ? 1 : 0.8;

  const pick = (e: MouseEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const i = Math.min(days - 1, Math.max(0, Math.floor(((e.clientY - box.top) / box.height) * days)));
    onDay(dayOf(first + i * DAY));
  };

  const legend = (
    <div className="chat-tip">
      <div>
        <b>Messages per day</b>, {dayOf(first)} (top) to {lastDay} (bottom).
      </div>
      <div>Grey bars: one lane per chat, in column order (1–{lanes}); longer bar, more messages.</div>
      <div>Outlined box with ◂: the day at the top of the view.</div>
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
            aria-label={`Messages per day in each chat, ${dayOf(first)} to ${lastDay}, one lane per chat in column order. Click to jump to a day; Go to date does the same from the keyboard.`}
            viewBox={`0 0 ${W} ${days}`}
            preserveAspectRatio="none"
          >
            {Array.from({ length: lanes - 1 }, (_, i) => (
              <line key={`l${i}`} className="ctl-density-lane" x1={(i + 1) * 10} x2={(i + 1) * 10} y1={0} y2={days} />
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
                    <title>{`${b.start.slice(0, 10)}, chat ${c + 1}: ${n} message${n === 1 ? "" : "s"}`}</title>
                  </rect>
                ) : null,
              ),
            )}
          </svg>
          {current != null && current >= 0 && current < days && (
            <span
              className="ctl-density-now"
              style={{ top: `${(current / days) * 100}%`, height: `max(6px, ${100 / days}%)` }}
              aria-label={`Day at the top of the view: ${currentDay}`}
              role="img"
            >
              <span className="ctl-density-pointer" aria-hidden>
                ◂
              </span>
            </span>
          )}
        </div>
      </div>
    </Tooltip>
  );
}
