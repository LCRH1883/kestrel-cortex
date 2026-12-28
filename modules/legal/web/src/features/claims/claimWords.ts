import type { ClaimRow, Side, Stance } from "@caseorg/api-client/api";

/** The words of the claims list and worksheet. Pure, for tests. */

/** An answer in one word, as the chips say it. */
export const STANCE_WORD: Record<Stance, string> = {
  alleges: "Alleges",
  admits: "Admitted",
  denies: "Denied",
  partly: "In part",
  no_knowledge: "Not known",
  not_answered: "No answer",
};

const plural = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;
export const passages = (n: number) => plural(n, "passage");

/** The list row's quiet line: "10 passages", or "No evidence yet". */
export function rowLine({ evidence: e }: Pick<ClaimRow, "evidence">): string {
  const total = e.supports + e.contradicts + e.context;
  return total ? passages(total) : "No evidence yet";
}

/** The same in full, for hover and screen readers: what is for, against and context only, and the events. */
export function rowDetail(c: Pick<ClaimRow, "evidence" | "event_count">): string {
  const { supports, contradicts, context } = c.evidence;
  const events = c.event_count ?? 0;
  return `${supports} for, ${contradicts} against, ${context} context; ${events ? `${plural(events, "event")} linked` : "no events linked"}`;
}

/** The answers to a claim, each different one once with who gave it, in the order the parties are listed. */
export function answers(c: Pick<ClaimRow, "positions" | "status">): { stance: Stance; who: string[] }[] {
  if (c.status === "agreed") return [{ stance: "admits", who: [] }];
  const out = new Map<Stance, string[]>();
  for (const p of c.positions) {
    if (p.stance === "alleges") continue;
    out.set(p.stance, [...(out.get(p.stance) ?? []), p.party]);
  }
  return [...out].map(([stance, who]) => ({ stance, who }));
}

/**
 * What a passage does, in the reader's terms. On a claim our side brings, a supporting passage helps us and a
 * contradicting one hurts us. On any other claim that would be wrong or unknown, so the words stay neutral.
 */
export function directionWords(side: Side | undefined) {
  return side === "ours"
    ? { supports: "Helps you", contradicts: "Hurts you", helps: "help", hurts: "hurt" }
    : { supports: "Supports the claim", contradicts: "Contradicts the claim", helps: "support", hurts: "contradict" };
}
