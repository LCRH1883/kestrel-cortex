import type { ReactNode } from "react";

/** Highlight ranges are code-point offsets from the server. */
export function Highlighted({ text, ranges }: { text: string; ranges: [number, number][] }) {
  const chars = Array.from(text);
  const sorted = [...(ranges ?? [])].sort((a, b) => a[0] - b[0]);
  const out: ReactNode[] = [];
  let pos = 0;
  sorted.forEach(([s, e], i) => {
    if (s < pos || e <= s) return;
    if (s > pos) out.push(chars.slice(pos, s).join(""));
    out.push(<mark key={i}>{chars.slice(s, e).join("")}</mark>);
    pos = e;
  });
  if (pos < chars.length) out.push(chars.slice(pos).join(""));
  return <>{out}</>;
}
