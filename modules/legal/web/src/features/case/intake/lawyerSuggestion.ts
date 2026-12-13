import { peopleApi } from "@caseorg/ui/people/api";
import { caseRolesApi } from "../people/api";
import type { Suggestions } from "./api";

type LawyerRow = Suggestions["lawyers"][number];

/**
 * Record the lawyer who signed a pleading: the person and firm (added when not recorded yet), and a Lawyer
 * entry acting for the filing party. A lawyer already in the case only gains the missing clients.
 */
export async function addLawyer(code: string, row: LawyerRow): Promise<string> {
  const clients = row.acts_for.map((a) => a.id);
  if (row.role_id) {
    await caseRolesApi.update(code, row.role_id, { acts_for: [...new Set([...row.acting, ...clients])] });
    return sentence(`${row.name} now acts for ${names(row)}`);
  }
  // The suggestion already showed any similar names; adding here is a deliberate new record.
  const partyId = row.party_id ?? (await peopleApi.create({ name: row.name, kind: "person", create_new: true })).party_id;
  const firmId = row.firm
    ? (row.firm_id ?? (await peopleApi.create({ name: row.firm, kind: "organization", create_new: true })).party_id)
    : null;
  await caseRolesApi.add(code, { party_id: partyId, role: "lawyer", firm_id: firmId, acts_for: clients, side: row.side });
  return sentence(`${row.name} added as a lawyer${clients.length ? ` for ${names(row)}` : ""}`);
}

export function lawyerNote(row: LawyerRow): string | undefined {
  if (row.state === "partly") {
    const missing = row.acts_for.filter((a) => !row.acting.includes(a.id)).map((a) => a.name);
    return `In the case, but not yet acting for ${missing.join(", ")}`;
  }
  if (!row.acts_for.length) return "Add the filing party first, so the lawyer can act for them.";
  if (row.similar.length) return `Similar name already recorded: ${row.similar.map((s) => s.name).join(", ")}`;
  return `Acts for ${names(row)}`;
}

/** End with one full stop, even after "Ltd." */
const sentence = (text: string) => (text.endsWith(".") ? text : `${text}.`);
const names = (row: LawyerRow) => row.acts_for.map((a) => a.name).join(", ");
