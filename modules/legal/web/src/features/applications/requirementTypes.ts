import type { OrderTermKind, OrderTermStatus } from "./types";

export type DueBasis = "" | "court" | "worked_out" | "none";

/** One thing an order tells someone to do (applications/requirements.py). */
export interface Requirement {
  id: number;
  /** Null for an order made without an application, such as a case plan order. */
  application: { id: number; title: string } | null;
  /** The order's document, else what a person called it. */
  order_name: string;
  determination_id: number;
  order: { family_id: number; label: string } | null;
  term_number: number;
  kind: OrderTermKind;
  summary: string;
  text: string;
  place: {
    version_id: number | null;
    page: number | null;
    paragraph: string;
    reader: { label: string; version: number; page: number | null; anchor: number | null } | null;
    missing: boolean;
    warning: string | null;
  };
  bound: { id: number; name: string; side: "ours" | "opposing" | "neutral" } | null;
  due_date: string | null;
  due_basis: DueBasis;
  due_basis_note: string;
  due_counted_from: string | null;
  trigger_event: string;
  status: OrderTermStatus;
  status_label: string;
  state: "open" | "on_hold" | "done" | "changed";
  overdue: boolean;
  done_on: string | null;
  /** The later requirement that took this one's place, when this case may read it. */
  changed_by: number | null;
  notes: string;
  proof: { family_id: number; title: string } | null;
  task: { id: number; title: string; status: string; status_label: string; due_date: string | null } | null;
  source_quality: string;
  source_quality_label: string;
}

/** A recorded result that a new requirement can be added to. */
export interface ResultOption {
  id: number;
  application: { id: number; title: string } | null;
  name: string;
  pronounced_on: string | null;
  order_family_id: number | null;
  /** The written order has arrived, so a requirement needs its page or paragraph. */
  written: boolean;
  source_quality_label: string;
}

export interface OrderRequirements {
  today: string;
  counts: { open: number; on_hold: number; done: number; changed: number; overdue: number; unassigned: number };
  requirements: Requirement[];
  unassigned: Requirement[];
  results: ResultOption[];
  /** What would look in an order: the app's built-in model or a local one. Null: it is not offered. */
  find_with: { name: string; built_in: boolean } | null;
}

/** What is also sent for a new order made without an application. */
export interface DirectOrder {
  pronounced_on: string | null;
  order_name: string;
  source_quality?: string;
}

/** What the Add and Edit window sends. */
export interface RequirementBody {
  exact_text: string;
  summary: string;
  party_bound_id: number | null;
  source_version_id: number | null;
  source_page: string | null;
  source_paragraph: string;
  due_basis: DueBasis;
  due_date: string | null;
  due_counted_from: string | null;
  due_basis_note: string;
  trigger_event: string;
  notes: string;
  changes?: { term_id: number; status: string };
  make_task?: boolean;
}
