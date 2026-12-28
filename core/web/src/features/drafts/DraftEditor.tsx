import { useQuery } from "@tanstack/react-query";
import { Result, Spin } from "antd";
import { lazy, Suspense } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { draftsApi } from "./draftsApi";
import { withoutTitle } from "../notes/noteWords";
import { isNote } from "./isNote";
import type { NoteParts } from "./MarkdownDraftEditor";
import { WordEditor } from "./WordEditor";

const MarkdownDraftEditor = lazy(() =>
  import("./MarkdownDraftEditor").then((module) => ({ default: module.MarkdownDraftEditor })),
);

const loadingDraft = (
  <div className="u4-loading">
    <Spin />
  </div>
);

/** The open note (Notes) or draft (Drafts). An address on the wrong one of the two leads to the right one. */
export function DraftEditor({ code, draftId, onOpenWord, note }: {
  code: string;
  draftId: number;
  /** Drafts only: open the Word file in Word. */
  onOpenWord?: (id: number) => Promise<void>;
  /** Notes only. */
  note?: NoteParts;
}) {
  const { search } = useLocation();
  const draft = useQuery({
    queryKey: ["draft", code, draftId],
    queryFn: async () => {
      const found = await draftsApi.get(code, draftId);
      return isNote(found) ? withoutTitle(found) : found;
    },
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });

  if (draft.isPending) {
    return loadingDraft;
  }
  if (draft.isError) {
    const notFound = draft.error instanceof ApiError && draft.error.status === 404;
    return (
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? "Note not found" : "Could not open this note"}
        subTitle={notFound ? `There is no note ${draftId} in ${code}.` : draft.error.message}
      />
    );
  }
  const reload = () => void draft.refetch();
  const key = `${draft.data.id}:${draft.dataUpdatedAt}`;
  if (isNote(draft.data) === !!onOpenWord) {
    return <Navigate to={`/c/${encodeURIComponent(code)}/${onOpenWord ? "notes" : "drafts"}/${draftId}${search}`} replace />;
  }
  if (draft.data.format === "docx" && onOpenWord) {
    return <WordEditor key={key} code={code} initial={draft.data} onReload={reload} onOpenWord={onOpenWord} />;
  }
  return (
    <Suspense fallback={loadingDraft}>
      <MarkdownDraftEditor key={key} code={code} initial={draft.data} onReload={reload} note={note} />
    </Suspense>
  );
}
