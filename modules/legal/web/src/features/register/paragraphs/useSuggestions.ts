import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { linkParagraphsToClaim, matchResponseToParagraphs, suggestVersionMatches } from "../api";
import type { RegisterFamilyDetail, RegisterVersion } from "../types";
import type { SuggestionEntry } from "./SuggestedMatches";

/** Suggested matches for a pleading's paragraphs: find them, apply one, or put one aside. */
export function useSuggestions(
  code: string, family: RegisterFamilyDetail, version: RegisterVersion,
  setError: (error: string | null) => void,
) {
  const queryClient = useQueryClient();
  const [open, setSuggestionsOpen] = useState(false);
  const [loading, setSuggestLoading] = useState(false);
  const [suggestions, setSuggestions] = useState<SuggestionEntry[]>([]);
  const [applyingKey, setApplyingKey] = useState<string | null>(null);

  async function handleSuggestMatches() {
    setError(null);
    setSuggestLoading(true);
    try {
      const res = await suggestVersionMatches(code, family.id, version.id);
      const filers = family.filers;
      const single = filers && (filers.groups.length || filers.parties.length > 1)
        ? null : filers?.parties[0]?.id ?? family.party?.id;
      setSuggestions(
        res.suggestions.map((item, idx) => ({
          key: `${item.kind}:${item.source_paragraph_id}:${item.claim_id ?? item.claim_local_id ?? (item.target_paragraph_ids ?? []).join(",")}:${idx}`,
          data: item,
          respondingPartyId: single,
          stance: item.suggested_stance,
        })),
      );
      setSuggestionsOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSuggestLoading(false);
    }
  }

  function handleDismissSuggestion(key: string) {
    setSuggestions((prev) => prev.filter((item) => item.key !== key));
  }

  function edit(entry: SuggestionEntry) {
    setSuggestions((prev) => prev.map((item) => item.key === entry.key ? entry : item));
  }

  async function handleApplySuggestion(entry: SuggestionEntry) {
    const s = entry.data;
    setError(null);
    setApplyingKey(entry.key);
    try {
      if (s.kind === "claim_link") {
        if (!s.claim_local_id) throw new Error("Find matches again to choose an existing allegation.");
        await linkParagraphsToClaim(code, {
          review_key: s.review_key,
          paragraph_ids: [s.source_paragraph_id],
          claim_local_id: s.claim_local_id,
          role: "material_fact",
          note: s.reason,
        });
      } else {
        if (!entry.respondingPartyId || !entry.stance || !s.target_paragraph_ids?.length) {
          throw new Error("Choose a responding party and position for the matched paragraphs.");
        }
        await matchResponseToParagraphs(code, {
          review_key: s.review_key,
          source_paragraph_ids: s.target_paragraph_ids,
          responding_paragraph_id: s.source_paragraph_id,
          responding_party_id: entry.respondingPartyId,
          stance: entry.stance,
          basis_kind: "express",
          // The response's own words, so the allegation page shows what was pleaded in answer.
          summary: s.quoted_passage ? `${family.display_label} ${s.source_paragraph_label}: ${s.quoted_passage}` : s.reason,
        });
      }
      setSuggestions((prev) => prev.filter((item) => item.key !== entry.key));
      void queryClient.invalidateQueries({ queryKey: ["register-paragraphs", code] });
      queryClient.invalidateQueries({ queryKey: ["claims", code] });
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      void queryClient.invalidateQueries({ queryKey: ["pleadings", code] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplyingKey(null);
    }
  }

  return {
    open, loading, suggestions, applyingKey, find: handleSuggestMatches, apply: handleApplySuggestion,
    edit, dismiss: handleDismissSuggestion, close: () => setSuggestionsOpen(false),
  };
}
