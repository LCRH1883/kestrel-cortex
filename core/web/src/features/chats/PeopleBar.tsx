import type { ReactNode } from "react";
import type { personOptions } from "./PersonFilter";

const SHOWN = 6;

/**
 * Who is in the chat and how much they wrote, under its toolbar. A name filters the chat by that person; pressing it
 * again shows everyone. The People filter in the find bar holds the full list.
 */
export function PeopleBar({ people, value, onChange, children }: {
  people: ReturnType<typeof personOptions>;
  value: string[];
  onChange: (keys: string[]) => void;
  children?: ReactNode;
}) {
  const ranked = [...people].filter((p) => p.count > 0 || value.includes(p.value)).sort((a, b) => b.count - a.count);
  const shown = ranked.slice(0, SHOWN);
  return (
    <div className="chat-peoplebar">
      <span className="chat-peoplebar-names" role="group" aria-label="People in this chat">
        {shown.map((p) => {
          const on = value.includes(p.value);
          return (
            <button key={p.value} type="button" className="chat-personchip" aria-pressed={on} title={`${p.detail} · ${on ? "Show everyone" : `Show only ${p.label}`}`}
              onClick={() => onChange(on ? value.filter((k) => k !== p.value) : [p.value])}>
              <span className="chip" data-colour={p.colour}>{p.label}</span>
              <span className="num">{p.count.toLocaleString()}</span>
            </button>
          );
        })}
        {ranked.length > shown.length && <span className="muted">and {ranked.length - shown.length} more</span>}
      </span>
      {children && <span className="chat-peoplebar-end">{children}</span>}
    </div>
  );
}
