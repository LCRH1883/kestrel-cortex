/** The All cases board: one lane per shown stage plus "No stage". Pure, for tests. */

export interface CaseStage {
  id: number;
  name: string;
  position: number;
  hidden: boolean;
}

export interface Lane<T> {
  /** null = No stage. */
  stageId: number | null;
  name: string;
  cases: T[];
}

/** Lanes in stage order. A case whose stage is hidden or gone shows under "No stage" until it is moved. */
export function boardLanes<T extends { stage?: number | null }>(cases: T[], stages: CaseStage[]): Lane<T>[] {
  const shown = [...stages].filter((s) => !s.hidden).sort((a, b) => a.position - b.position || a.id - b.id);
  const ids = new Set(shown.map((s) => s.id));
  const none: Lane<T> = { stageId: null, name: "No stage", cases: [] };
  const lanes = shown.map((s): Lane<T> => ({ stageId: s.id, name: s.name, cases: [] }));
  const byId = new Map(lanes.map((l) => [l.stageId, l]));
  for (const c of cases) {
    const lane = c.stage != null && ids.has(c.stage) ? byId.get(c.stage) : none;
    lane!.cases.push(c);
  }
  return [none, ...lanes];
}

/** The stage ids with `id` moved one place, for the Customise stages list. */
export function reorderStages(stages: CaseStage[], id: number, step: -1 | 1): number[] {
  const ids = [...stages].sort((a, b) => a.position - b.position || a.id - b.id).map((s) => s.id);
  const i = ids.indexOf(id);
  const j = i + step;
  if (i < 0 || j < 0 || j >= ids.length) return ids;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  return ids;
}

/** All cases view tabs: All, one per shown stage in order, then No stage, each with its count. */
export function stageTabs<T extends { stage?: number | null }>(cases: T[], stages: CaseStage[]) {
  const [none, ...shown] = boardLanes(cases, stages);
  return [
    { key: "all", label: "All", count: cases.length },
    ...shown.map((l) => ({ key: String(l.stageId), label: l.name, count: l.cases.length })),
    { key: "none", label: none.name, count: none.cases.length },
  ];
}

/** The mark beside a stage's name. The stages every install starts with have their own; any other gets a plain ring. */
export function stageMark(name: string): { mark: string; tone: "ok" | "warn" | "info" | "neutral" } {
  const known = { new: ["m-pending", "neutral"], active: ["m-running", "info"], waiting: ["m-warn", "warn"], closed: ["m-ok", "ok"] } as const;
  const [mark, tone] = known[name.trim().toLowerCase() as keyof typeof known] ?? ["m-ring", "neutral"];
  return { mark, tone };
}

/** The cases a tab shows. A tab whose stage is gone or hidden shows all cases. */
export function casesInTab<T extends { stage?: number | null }>(cases: T[], stages: CaseStage[], tab: string): T[] {
  if (tab === "all") return cases;
  const lane = boardLanes(cases, stages).find((l) => (l.stageId === null ? "none" : String(l.stageId)) === tab);
  return lane ? lane.cases : cases;
}
