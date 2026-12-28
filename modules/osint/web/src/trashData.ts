export type TrashKind = "original" | "investigation";

export interface TrashItem {
  kind: TrashKind;
  id: number;
  title: string;
  trashed_at: string;
  reports: number;
  filename?: string;
  size?: number;
  version?: number;
  investigation?: string;
}

export interface ErasurePlan extends TrashItem {
  removed: Record<string, number>;
  uncited: Record<string, number>;
  file_shared: boolean;
}

export const trashKey = ["trash"] as const;

const names: Record<string, [string, string]> = {
  originals: ["original file", "original files"], findings: ["finding", "findings"],
  transcripts: ["transcript", "transcripts"],
  hypotheses: ["hypothesis", "hypotheses"], research: ["research entry", "research entries"],
  work: ["task or lead", "tasks and leads"], entities: ["entity", "entities"],
  relationships: ["relationship", "relationships"], attributes: ["entity detail", "entity details"],
  timeline: ["timeline event", "timeline events"], places: ["place", "places"],
};

export function countList(counts: Record<string, number>) {
  return Object.entries(counts).map(([kind, count]) =>
    `${count.toLocaleString()} ${(names[kind] ?? ["record", "records"])[count === 1 ? 0 : 1]}`);
}
