import { useQueryClient } from "@tanstack/react-query";
import { App } from "antd";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { draftsApi, newKey, type DraftDetail } from "./draftsApi";
import { createDraftSaving, type DraftSavingOptions, type SaveState } from "./draftSaving";

type EditorOptions<Body> = Pick<DraftSavingOptions<Body>, "current" | "capture" | "submit" | "clear" | "onSaved"> & {
  onClose?: (captured: Promise<void>) => void;
};

export function useDraftSaving<Body>(code: string, initial: DraftDetail, options: EditorOptions<Body>) {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { id, revision } = initial;
  const word = initial.format === "docx";
  const [state, setState] = useState<SaveState>({ kind: "clean", rev: revision.number, at: revision.created_at });
  // Each editor is keyed by draft and load time. The callbacks read live refs for that mount.
  const [saving] = useState(() => createDraftSaving({
    ...options,
    initial,
    delay: word ? 4000 : 1500,
    retryDelay: word ? 8000 : 5000,
    newKey,
    retryable: (err) => !(err instanceof ApiError) || err.status === 0 || err.status >= 500,
    onState: setState,
    onSaved(draft) {
      options.onSaved(draft);
      void queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      void queryClient.invalidateQueries({ queryKey: ["draft-revisions", code, id] });
      void queryClient.invalidateQueries({ queryKey: ["notes", code] });
    },
  }));

  useEffect(() => {
    saving.start();
    const warn = (event: BeforeUnloadEvent) => {
      if (saving.busy()) event.preventDefault();
    };
    const flush = () => {
      if (document.visibilityState === "hidden") void saving.save();
    };
    window.addEventListener("beforeunload", warn);
    document.addEventListener("visibilitychange", flush);
    return () => {
      window.removeEventListener("beforeunload", warn);
      document.removeEventListener("visibilitychange", flush);
      const captured = saving.close();
      options.onClose?.(captured);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saving]);

  async function copyRevision(number: number, source: "history" | "conflict" = "history") {
    try {
      const copy = await draftsApi.copyRevision(code, id, number);
      void queryClient.invalidateQueries({ queryKey: ["drafts", code] });
      void queryClient.invalidateQueries({ queryKey: ["notes", code] });
      if (!saving.active) return;
      message.success(`Saved as a separate ${word ? "draft" : "note"}: ${copy.title}`);
      if (saving.canLeaveAfterCopy(source === "conflict" ? number : undefined)) {
        navigate(`/c/${code}/drafts/${copy.id}`);
      }
    } catch (err) {
      message.error(`Could not create the copy: ${err instanceof Error ? err.message : err}`);
    }
  }

  function makeMineLatest(head: number) {
    saving.setBase(head);
    void saving.save();
  }

  return { state, saving, copyRevision, makeMineLatest };
}
