import { useQuery } from "@tanstack/react-query";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { claimUrl } from "@caseorg/ui/links/urls";
import { memoApi } from "./api";

/** Above a research memo an AI wrote: what the AI was not given. Not in the memo's text, so never in what is filed. */
export function MemoNotice({ code, id }: { code: string; id: number }) {
  const memo = useQuery({ queryKey: ["research-memo-of-draft", code, id], queryFn: () => memoApi.ofDraft(code, id), retry: false }).data;
  if (!memo?.some_left_out) return null;
  return (
    <div className="u4-alert ant-alert">
      <div>
        <LeftOutAll code={code} places={memo.left_out} records={memo.left_out_text} some
          to={{ url: claimUrl(code, memo.claim.local_id), label: `Open allegation ${memo.claim.local_id}` }} />
      </div>
    </div>
  );
}
