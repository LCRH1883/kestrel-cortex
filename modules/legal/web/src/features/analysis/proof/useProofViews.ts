import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import type { RefObject } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { proofApi, proofKeys, requestConfig, type ProofRequest, type ProofView } from "./api";
import type { ProofCanvasHandle } from "./ProofCanvas";

/** Saved proof views: the scope, the display options and where the boxes stand. Never the reasoning itself. */
export function useProofViews({ code, ready, req, viewId, label, canvas, onOpen, onView }: {
  code: string;
  ready: boolean;
  req: ProofRequest;
  viewId?: number;
  /** What the map shows, for the name of a new view. */
  label?: string;
  canvas: RefObject<ProofCanvasHandle | null>;
  onOpen: (v: ProofView) => void;
  /** The open view changed (saved as a new one, closed or deleted). */
  onView: (id: number | undefined) => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const views = useQuery({ queryKey: proofKeys.views(code), queryFn: () => proofApi.views(code), enabled: ready, retry: false });
  const save = useMutation({
    mutationFn: async (name?: string) => {
      const config = requestConfig(req);
      if (!config) throw new Error("Choose a claim, element, argument or reasoning step first.");
      const positions = canvas.current?.positions() ?? [];
      const current = views.data?.find((v) => v.id === viewId);
      const view =
        name || !current
          ? await proofApi.createView(code, name || `${label ?? "Proof map"} · layout`, config)
          : await proofApi.updateView(code, current.id, { revision: current.revision, config });
      if (positions.length) await proofApi.savePositions(code, view.id, positions);
      return view;
    },
    onSuccess: (view) => {
      qc.invalidateQueries({ queryKey: proofKeys.views(code) });
      qc.invalidateQueries({ queryKey: proofKeys.all(code) });
      onView(view.id);
      message.success(`Saved the layout in “${view.name}”.`);
    },
    onError: (e: Error) =>
      message.error(e instanceof ApiError && e.status === 409 ? "This view changed elsewhere. Reopen it and try again." : e.message),
  });
  const rename = useMutation({
    mutationFn: ({ v, name }: { v: ProofView; name: string }) => proofApi.updateView(code, v.id, { revision: v.revision, name }),
    onSuccess: () => qc.invalidateQueries({ queryKey: proofKeys.views(code) }),
    onError: (e: Error) => message.error(e.message),
  });
  const remove = useMutation({
    mutationFn: (v: ProofView) => proofApi.deleteView(code, v.id),
    onSuccess: (_r, v) => {
      qc.invalidateQueries({ queryKey: proofKeys.views(code) });
      if (v.id === viewId) onView(undefined);
    },
    onError: (e: Error) => message.error(e.message),
  });
  return {
    views: views.data,
    viewId,
    saving: save.isPending,
    open: onOpen,
    close: () => onView(undefined),
    save: (name?: string) => save.mutate(name),
    rename: (v: ProofView, name: string) => rename.mutate({ v, name }),
    remove: (v: ProofView) => remove.mutate(v),
  };
}

export type ProofViews = ReturnType<typeof useProofViews>;
