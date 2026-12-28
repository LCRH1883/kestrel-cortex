import { useQueryClient } from "@tanstack/react-query";
import { App as AntApp } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/api";
import { useNoteWindow } from "@caseorg/ui/notes/noteWindow";

export type NoteFormat = "markdown" | "docx";

/**
 * "Note from this passage", for every viewer. Give it the passage's saved anchor (or how to save it): the note quotes
 * its words, names its place, and opens in the note window beside the source, so the reading place is kept.
 * `create` answers whether the note was made; a failure has been told to the user.
 */
export function usePassageNote(code: string) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const notes = useNoteWindow();
  const [busy, setBusy] = useState<NoteFormat | null>(null);

  async function create(anchor: () => Promise<{ id: number }>, format: NoteFormat = "markdown"): Promise<boolean> {
    setBusy(format);
    try {
      const { id } = await anchor();
      const made = await api<{ id: number; url?: string }>(`proceedings/${encodeURIComponent(code)}/drafts/from-source`, {
        method: "POST",
        body: JSON.stringify({ anchor_ids: [id], format }),
      });
      void qc.invalidateQueries({ queryKey: ["notes", code] });
      if (format === "markdown" && notes) notes.openNote(code, made.id);
      else navigate(made.url ?? `/c/${code}/drafts/${made.id}`);
      return true;
    } catch (e) {
      const unavailable = e instanceof ApiError && (e.status === 501 || (e.status === 404 && e.message === "Not Found"));
      if (unavailable) message.info("Notes are not available yet");
      else message.error((e as Error).message);
      return false;
    } finally {
      setBusy(null);
    }
  }

  return { create, busy };
}
