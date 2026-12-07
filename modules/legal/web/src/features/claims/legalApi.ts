// Calls and types for arguments, authorities and paper locations on the claim worksheet
// (server/arguments, server/authorities, server/cases/api.py claim brief).

import { ApiError, csrfHeader, type ClaimBrief } from "@caseorg/api-client/api";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";
import type { AuthorityUse } from "../authorities/types";
import type { ChronEvent } from "@caseorg/core-web/features/chronology/types";

/** A binder leaf in this proceeding that prints the cited page. */
export interface PaperPlace {
  edition: number;
  binder: string;
  volume: number;
  tab: string;
  leaf: number;
  printed_label: string;
  source_page: number | null;
  frozen: boolean;
  alias: string | null;
  passage: boolean;
}

export type UseWithPaper = EvidenceUse & { paper?: PaperPlace[] };

export type ArgumentSide = "ours" | "opposing" | "neutral";

export interface ArgumentRow {
  id: number;
  claim: string;
  claim_title: string;
  side: ArgumentSide;
  side_label: string;
  party: { id: number; name: string; short_name: string; role_label: string } | null;
  title: string;
  text: string;
  open_questions: string;
  status: "draft" | "final";
  order: number;
  author: string;
  updated_at: string;
  evidence: { link_id: number; role: "supports" | "contradicts" | "context"; note: string; use: UseWithPaper }[];
  authorities: AuthorityUse[];
}

/** A paragraph of an imported pleading (document register) linked to the allegation. */
export interface RegisterPleaded {
  id: number;
  label: string;
  part: string;
  text: string;
  page: number | null;
  role: string;
  role_label: string;
  family_id: number;
  family_title: string;
  doc_type: string;
  version_id: number;
  version_number: number;
  is_current: boolean;
  filed_on: string | null;
  evidence_label: string | null;
  evidence_version: number | null;
}

/** The claim brief with its sections typed. */
export type LegalBrief = Omit<ClaimBrief, "evidence_uses" | "arguments" | "authorities" | "events"> & {
  register_pleaded?: RegisterPleaded[];
  evidence_uses: UseWithPaper[];
  arguments: ArgumentRow[];
  authorities: AuthorityUse[];
  events: ChronEvent[];
};

export async function apiDelete(path: string): Promise<void> {
  const res = await fetch(`/api/${path}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* no body */
    }
    throw new ApiError(res.status, detail);
  }
}

export function paperLabel(p: PaperPlace): string {
  return `Ed. ${p.edition} · Vol. ${p.volume} · Tab ${p.tab} · leaf ${p.leaf}`;
}
