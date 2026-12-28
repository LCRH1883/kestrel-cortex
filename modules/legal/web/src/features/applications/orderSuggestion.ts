import { formatDate } from "@caseorg/ui/time/zoneTime.ts";
import { EMPTY_DUE } from "../calendar/dueDraft.ts";
import { bodyOf, type RequirementDraft } from "./requirementDraft.ts";

/** What AI found in an order, waiting for a person (applications/proposal_handlers.py). No React. */
export interface OrderSuggestion {
  id: number;
  title: string;
  /** Why it cannot be accepted, e.g. the order was withdrawn; "" when it can. */
  accept_blocked: string;
  citations: { label?: string; version?: number | null; page?: number | null }[];
  payload: {
    source_uuid: string;
    page: number;
    paragraph: string;
    words: string;
    due_date: string;
    /** "" when a person must still say which date counts. */
    due_basis: "" | "court" | "worked_out" | "none";
    starts: string;
    /** Only when the page's text came from a scan: what to check. */
    read_from?: string;
    party_name: string;
    order: string;
    goes_under: string;
    still_to_choose: string[];
    order_id: number;
    party_id: number | null;
    /** 0: the order itself, made without an application. Null: a person must choose. */
    result_id: number | null;
  };
}

/** "Order for particulars, page 3, para. 7" */
export const suggestionPlace = ({ payload: p }: OrderSuggestion) =>
  [p.order, `page ${p.page}`, p.paragraph && `para. ${p.paragraph}`].filter(Boolean).join(", ");

/** What the order says about the time. The app never works a date out. */
export function suggestionDate({ payload: p }: OrderSuggestion): string {
  if (p.due_date) return `Due ${formatDate(p.due_date)}, ${p.read_from ? "as read from a scan" : "as written in the order"}.`;
  if (!p.due_basis) return "The order writes a date that you need to read yourself.";
  return p.starts ? `The order gives no day, only: “${p.starts}”.` : "The order gives no date.";
}

export const suggestionWho = ({ payload: p }: OrderSuggestion) =>
  p.party_name ? `Who: ${p.party_name}.` : "Who: left empty, because the words do not name one party of this case.";

/** "Choose the date and the result it belongs to before you accept." or "". */
export const suggestionMissing = ({ payload: p }: OrderSuggestion) =>
  p.still_to_choose.length ? `Choose ${p.still_to_choose.join(" and ")} before you accept.` : "";

/** The Add window, filled in from the suggestion. */
export const suggestionDraft = ({ title, payload: p }: OrderSuggestion): RequirementDraft => ({
  result: p.result_id, made: "", name: "", source: "", version: p.order_id, page: String(p.page), paragraph: p.paragraph, text: p.words,
  summary: title === p.words ? "" : title.slice(0, 240), who: p.party_id, due: { ...EMPTY_DUE, basis: p.due_basis, due: p.due_date, starts: p.starts },
  changes: null, how: "replaced", task: false, notes: "",
});

/** What accepting sends after Edit. The words, their page and the order stay as they were found. */
export function editedSuggestion(s: OrderSuggestion, d: RequirementDraft) {
  const body = bodyOf(d, true);
  return {
    title: body.summary || s.payload.words.slice(0, 300),
    payload: {
      source_uuid: s.payload.source_uuid, words: s.payload.words, page: s.payload.page, paragraph: body.source_paragraph,
      party_id: body.party_bound_id, result_id: d.result, due_date: body.due_date, due_basis: body.due_basis,
      due_counted_from: body.due_counted_from, due_basis_note: body.due_basis_note, starts: body.trigger_event, notes: body.notes,
    },
  };
}
