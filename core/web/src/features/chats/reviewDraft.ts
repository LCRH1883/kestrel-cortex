import type { Filed } from "./MessageLinks";
import type { Direction } from "./types";

/** A private import as the review pane reads it: its messages, their marks and the named sections. */
export type Mark = "ignore" | "confidential";
export type Section = { id: number; name: string; status: Mark; label: string; ranges: [number, number][]; count: number };
export type Row = { sender_seq?: number; phone?: string; handle?: string; clock?: string; direction?: Direction; kind?: string; seq: number; day: string; time: string; sender: string; body: string };
export type Links = { owner_seq: number | null; links: Record<number, number> };
export type Draft = Links & { filed: Filed[]; name: string; rows: Row[]; marks: Record<number, Mark>; revision: number; sections: Section[] };
/** What is about to be filed: the chosen messages and the ids of the Confidential sections ticked in. */
export type Outgoing = { selection: number[]; full: boolean; include: number[] };

export const labels = { ignore: "Ignored", confidential: "Confidential" } as const;
export const verbs = { ignore: "Ignore…", confidential: "Mark confidential…" } as const;
