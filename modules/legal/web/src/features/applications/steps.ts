/** The steps an application goes through, in order. */
const STEPS = ["preparing", "served", "set", "heard", "decided"];
export const STEP_COUNT = STEPS.length;

/** How far an application is (0 when it left the usual steps: adjourned or withdrawn) and the colour of its chip. */
export function stepOf(status: string): { done: number; tone: "ok" | "info" | "warn" | "neutral" } {
  if (status === "decided" || status === "resolved") return { done: STEP_COUNT, tone: "ok" };
  if (status === "adjourned") return { done: 0, tone: "warn" };
  const at = STEPS.indexOf(status);
  return { done: at + 1, tone: at > 0 ? "info" : "neutral" };
}
