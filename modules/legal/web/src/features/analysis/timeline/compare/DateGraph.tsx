import { useRef, useState } from "react";
import { monthLabel, monthRange, type MonthBucket } from "./compareLanes";
import "./compare.css";

interface Props {
  buckets: MonthBucket[];
  /** The date filter now set (YYYY-MM-DD, inclusive), shown as marked bars. */
  from?: string;
  to?: string;
  onRange: (from: string, to: string) => void;
}

/**
 * Events per month, the count printed under each bar. Drag across bars (or click one, Shift-click another) to set
 * the date filter; the chosen months are underlined as well as shaded, and the filter bar names the dates.
 */
export function DateGraph({ buckets, from, to, onRange }: Props) {
  const [drag, setDrag] = useState<{ start: string; end: string } | null>(null);
  const anchor = useRef<string | null>(null);
  if (!buckets.length) return null;
  const max = Math.max(1, ...buckets.map((b) => b.count));
  const inRange = (month: string) => {
    if (drag) {
      const [lo, hi] = drag.start <= drag.end ? [drag.start, drag.end] : [drag.end, drag.start];
      return month >= lo && month <= hi;
    }
    return !!from && !!to && month >= from.slice(0, 7) && month <= to.slice(0, 7);
  };
  const finish = () => {
    if (!drag) return;
    const r = monthRange(drag.start, drag.end);
    setDrag(null);
    onRange(r.from, r.to);
  };
  return (
    <div className="cmp-graph">
      <p className="cmp-graph-head">Events per month<br />Drag to set dates</p>
      <div
        className="cmp-bars"
        role="group"
        aria-label="Events per month"
        onPointerLeave={() => drag && finish()}
        onPointerUp={finish}
      >
        {buckets.map((b, i) => {
          const on = inRange(b.month);
          return (
            <button
              key={b.month}
              type="button"
              className={`cmp-bar${on ? " on" : ""}`}
              aria-pressed={on}
              aria-label={`${monthLabel(b.month, true)}: ${b.count} ${b.count === 1 ? "event" : "events"}${on ? ", in the date filter" : ""}`}
              title={`${monthLabel(b.month, true)} · ${b.count}`}
              onPointerDown={(e) => {
                if (e.shiftKey) return;
                e.preventDefault();
                // Touch captures the pointer on the first bar; release it so the drag reaches the others.
                if (e.currentTarget.hasPointerCapture?.(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
                setDrag({ start: b.month, end: b.month });
              }}
              onPointerEnter={() => drag && setDrag({ ...drag, end: b.month })}
              onClick={(e) => {
                // Pointer drags finish on pointerup; keyboard and Shift-click land here.
                if (e.detail !== 0 && !e.shiftKey) {
                  anchor.current = b.month;
                  return;
                }
                const start = e.shiftKey && anchor.current ? anchor.current : b.month;
                anchor.current = b.month;
                const r = monthRange(start, b.month);
                onRange(r.from, r.to);
              }}
            >
              <span className="cmp-col" style={{ height: `${Math.round((b.count / max) * 32)}px` }} aria-hidden />
              <span className="cmp-month">{monthLabel(b.month, i === 0)} · <b>{b.count}</b></span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
