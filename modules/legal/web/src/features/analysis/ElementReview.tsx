import { CheckOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button } from "antd";
import { ApiError } from "@caseorg/api-client/api";
import { analysisApi, type ElementRow } from "./api";
import { acceptBody, elementReviewWord, isProposed } from "./elementReviewWords";
import "./elementReview.css";

/** The element's review state: "Proposed" in a dashed outline (shape and word, not colour), else the plain word. */
export function ElementState({ status }: { status?: string | null }) {
  const word = elementReviewWord(status);
  if (!word) return null;
  return isProposed(status)
    ? <span className="el-proposed" title="Added from a template or suggested; not yet reviewed">{word}</span>
    : <span className="el-state">{word}</span>;
}

/** Accept a proposed element: marks it reviewed. Refreshes the claim's elements, the proof map and the matrix. */
export function AcceptElement({ code, element }: { code: string; element: Pick<ElementRow, "id" | "label" | "revision" | "review_status"> }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const accept = useMutation({
    mutationFn: () => analysisApi.updateElement(code, element.id, acceptBody(element)),
    onSuccess: () => {
      for (const key of [["claim-elements", code], ["proof", code], ["matrix", code]]) qc.invalidateQueries({ queryKey: key });
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't accept the element."),
  });
  if (!isProposed(element.review_status)) return null;
  return (
    <Button size="small" icon={<CheckOutlined aria-hidden />} loading={accept.isPending} onClick={() => accept.mutate()}
      aria-label={`Accept element ${element.label}`}>
      Accept
    </Button>
  );
}
