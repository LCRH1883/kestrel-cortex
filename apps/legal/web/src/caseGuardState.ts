/**
 * Whether the case named in the address exists. "checking" while the case list loads, or while it is fetched once
 * more for a code it does not hold yet (a case started a moment ago); "missing" only after that fresh look.
 */
export type CaseGuardState = "ok" | "checking" | "missing";

export function caseGuardState(
  code: string | undefined,
  codes: string[] | undefined,
  rechecked: boolean,
): CaseGuardState {
  if (!code || !codes) return code ? "checking" : "ok";
  if (codes.includes(code)) return "ok";
  return rechecked ? "missing" : "checking";
}
