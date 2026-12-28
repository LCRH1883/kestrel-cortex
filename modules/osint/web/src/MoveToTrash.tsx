import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { DeleteOutlined } from "@caseorg/ui/icons";
import { Dialog, Failure } from "./controls";
import { investigationUrl } from "./data";
import { originalsKey, originalsPath } from "./evidenceData";
import { trashKey } from "./trashData";

export function MoveToTrash({ id, original, title }: { id: number; original?: number; title: string }) {
  const [asking, setAsking] = useState(false);
  const client = useQueryClient();
  const navigate = useNavigate();
  const move = useMutation({
    mutationFn: () => api<void>(original ? `${originalsPath(id)}/${original}/trash` : `investigations/${id}/trash`, { method: "POST" }),
    onSuccess: () => {
      navigate(original ? investigationUrl(id, "evidence") : "/investigations", { replace: true });
      client.removeQueries({ queryKey: original ? [...originalsKey(id), original] : ["investigations", id] });
      void client.invalidateQueries({ queryKey: original ? ["investigations", id] : ["investigations"] });
      void client.invalidateQueries({ queryKey: trashKey });
    },
  });
  return <>
    <button type="button" className="quiet" onClick={() => setAsking(true)}><DeleteOutlined /> Move to Trash</button>
    {asking && <Dialog title="Move to Trash?" busy={move.isPending} close={() => setAsking(false)}>
      <p><strong>{title}</strong></p>
      <p className="dialog-text">{original
        ? "Findings, reports and other records that cite this file are hidden with it. Restore it from the Trash to bring them back."
        : "Everything in this investigation is hidden with it. Restore it from the Trash to bring it back."}</p>
      {move.isError && <Failure error={move.error} />}
      <footer className="form-actions">
        <button type="button" className="secondary" autoFocus disabled={move.isPending} onClick={() => setAsking(false)}>Cancel</button>
        <button type="button" className="danger" disabled={move.isPending} onClick={() => move.mutate()}>
          {move.isPending ? "Moving…" : "Move to Trash"}</button>
      </footer>
    </Dialog>}
  </>;
}
