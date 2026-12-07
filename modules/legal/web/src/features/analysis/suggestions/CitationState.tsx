import { citationsText } from "./api";

/** Citation state in words plus a shaped mark (tick / triangle), never colour alone. */
export function CitationState({ s }: { s: { citations_ok: boolean; problem_count: number } }) {
  const ok = s.citations_ok && s.problem_count === 0;
  return (
    <span className={`sg-cites ${ok ? "sg-cites-ok" : "sg-cites-bad"}`}>
      <span className={`dot ${ok ? "m-ok" : "m-warn"}`} aria-hidden /> {citationsText(s)}
    </span>
  );
}
