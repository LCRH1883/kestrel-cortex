/**
 * Inbox → AI suggestions: where the record an accepted suggestion created lives, so "Created record" can link to it.
 * ``summary`` is what the accept step described (``Proposal.created_summary``): a claim's local id, an item's label…
 * Older suggestions have no summary; those link only when the record opens by its id.
 */
import {
  argumentUrl, claimUrl, chronologyEventUrl, courtTimelineUrl, draftUrl, evidenceUrl, readerUrl, taskUrl,
} from "@caseorg/ui/links/urls.ts";

export function createdRecordUrl(
  code: string,
  type: string | null | undefined,
  id: string | number | null | undefined,
  summary?: Record<string, unknown> | null,
): string | null {
  const text = (key: string) => (typeof summary?.[key] === "string" && summary[key] ? (summary[key] as string) : null);
  const has = id !== null && id !== undefined && id !== "";
  switch (type) {
    case "drafts.WorkingDocument":
      return has ? draftUrl(code, id) : null;
    case "chronology.Event":
      return has ? chronologyEventUrl(code, id) : null;
    case "task":
      return has ? taskUrl(code, id) : null;
    case "applications.OrderTerm":
      return has ? `/c/${encodeURIComponent(code)}/applications?term=${encodeURIComponent(String(id))}` : null;
    case "court_date":
      return courtTimelineUrl(code, has ? { date: id } : {});
    case "arguments.Argument":
      return has ? argumentUrl(code, id) : null;
    case "cases.ClaimIssue": {
      const claim = text("local_id");
      return claim ? claimUrl(code, claim) : null;
    }
    case "cases.Position":
    case "arguments.EvidenceUse": {
      const claim = text("claim_local_id");
      if (!claim) return null;
      const at = !has ? {} : type === "cases.Position" ? { position: id } : { use: id };
      return claimUrl(code, claim, at);
    }
    case "citations.SourceComment": {
      const label = text("label");
      const anchor = Number(summary?.anchor_id);
      const version = Number(summary?.version);
      return label && anchor > 0 && version > 0
        ? readerUrl(code, label, version, Number(summary?.page) || null, { anchor })
        : null;
    }
    case "ai.DocumentTranslation": {
      const label = text("label");
      return label ? readerUrl(code, label, Number(summary?.version) || null, Number(summary?.page) || null) : null;
    }
    case "review.ItemTag": {
      const label = text("label");
      return label ? evidenceUrl(code, label) : null;
    }
    case "binders.BinderEdition":
      return has ? `/c/${encodeURIComponent(code)}/binders?edition=${encodeURIComponent(String(id))}` : null;
    case "documents.SavedEvidenceView":
      if (!has) return null;
      return text("list") === "chronology"
        ? `/c/${encodeURIComponent(code)}/chronology?saved=${encodeURIComponent(String(id))}`
        : `/c/${encodeURIComponent(code)}/evidence?view=all&sort=custom&saved=${encodeURIComponent(String(id))}`;
    case "people.CasePersonNote":
      return has ? `/c/${encodeURIComponent(code)}/people?person=${encodeURIComponent(String(id))}` : null;
    case "ai.Snippet":
      return has ? `/c/${encodeURIComponent(code)}/suggestions?show=all&sel=snippet:${encodeURIComponent(String(id))}` : null;
    default:
      return null;
  }
}
