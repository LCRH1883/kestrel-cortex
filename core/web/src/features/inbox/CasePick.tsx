import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api } from "@caseorg/api-client/api";
import { CheckOutlined } from "@caseorg/ui/icons";
import { CaseChoiceList } from "@caseorg/ui/cases/CaseChoiceList";
import { eitherCase, fitWords, suggestedCases, suggestedFirst, type CaseHints, type PageHints } from "./caseHintWords";
import "./inboxForms.css";

/**
 * "Where does this belong?": every case, the ones these items seem to belong in first, each with why. Choosing a case
 * only fills in the form. No AI reads the item.
 */
export function CasePick({ ids, label, cases, value, onChange, multiple, disabled, empty }: {
  ids: number[];
  label: string;
  cases: { code: string; title: string; note?: string }[];
  value: string[];
  onChange: (codes: string[]) => void;
  multiple: boolean;
  disabled?: boolean;
  empty: ReactNode;
}) {
  const idKey = ids.join(",");
  const hints = useQuery({
    queryKey: ["inbox", "case-hints", idKey],
    queryFn: () => api<CaseHints>(`inbox/case-hints?ids=${idKey}`),
    enabled: ids.length > 0,
    staleTime: 30_000,
  });
  // One item and more than one suggestion: say so when the first ones fit equally well.
  const single = useQuery({
    queryKey: ["inbox", "case-hints", "each", idKey],
    queryFn: ({ signal }) => api<PageHints>(`inbox/case-hints?each=1&ids=${idKey}`, { signal }),
    enabled: ids.length === 1 && (hints.data?.suggestions.length ?? 0) > 1,
    staleTime: 30_000,
  });
  const equal = (suggestedCases(single.data?.each[idKey])?.codes ?? []).filter((code) => cases.some((c) => c.code === code));
  const ordered = suggestedFirst(cases, hints.data?.suggestions ?? []);
  const suggested = ordered.some((c) => c.hint);
  return (
    <div className="case-pick">
      {equal.length > 1 && <p className="note">{eitherCase(equal).replace(" or ", " and ")} fit equally well.</p>}
      <CaseChoiceList label={label} multiple={multiple} value={value} onChange={onChange} disabled={disabled} empty={empty}
        options={ordered.map(({ code, title, note, hint }) => {
          const fit = hint && fitWords(hint.matched, hints.data?.items ?? 1);
          return {
            value: code,
            text: title,
            note,
            label: <>
              <span className="mono">{code}</span> <span className="case-pick-title">{title}</span>
              {hint && <span className="case-pick-why">
                <span className="sr-only">Suggested: </span>
                {[fit, ...hint.reasons].filter(Boolean).map((why) => (
                  <span key={why}><CheckOutlined aria-hidden />{why}</span>
                ))}
              </span>}
            </>,
          };
        })} />
      {suggested && <p className="note">
        Suggested from the thread, the court file number, the parties and earlier emails. No AI reads the item.
      </p>}
    </div>
  );
}
