import { useNavigate } from "react-router-dom";
import { type EvidenceArea } from "@caseorg/core-web/features/evidence/evidenceAreas";

/**
 * What an evidence item can also be filed as in a legal case: a court document (opens Add document with the item
 * chosen; the court document gets its own CD- copy and the evidence stays evidence).
 */
export function useLegalEvidenceAreas(code: string): EvidenceArea[] {
  const navigate = useNavigate();
  return [
    {
      key: "court_documents",
      label: "File as court document",
      moveTo: (r) => navigate(`/c/${code}/documents?register_evidence=${encodeURIComponent(r.label)}`),
    },
    {
      // Court case → Productions, with "Add documents" open and the item chosen.
      key: "production",
      label: "Add to production",
      moveTo: (r) => navigate(`/c/${code}/productions?add=${encodeURIComponent(r.label)}`),
      accepts: (r) => !r.area,
    },
  ];
}
