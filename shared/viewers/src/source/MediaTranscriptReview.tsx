import { useMutation, useQueryClient } from "@tanstack/react-query";
import { EditOutlined } from "@caseorg/ui/icons";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { Alert, Button, Input } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import type { TimedWord } from "./mediaWords";

type Patch = { status: "checked" | "candidate" } | { edit: { segment: number; word: number; text: string } };

/** PATCH the transcript (mark checked, or correct a word) and show the answer at once. */
export function useTranscriptPatch(base: string, queryKey: unknown[]) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Patch) => api<unknown>(base, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: (next) => {
      qc.setQueryData(queryKey, next);
      // An open passage says whether its saved words still match the transcript.
      void qc.invalidateQueries({ queryKey: ["anchor"] });
    },
  });
}

/** Beside the transcript's heading: mark the transcript checked (or not), and turn word correction on or off. */
export function TranscriptReviewBar({ status, checkedBy, edits, editing, onEditing, patch }: {
  status: string;
  checkedBy: string;
  edits: number;
  editing: boolean;
  onEditing: (on: boolean) => void;
  patch: ReturnType<typeof useTranscriptPatch>;
}) {
  const checked = status === "checked";
  return (
    <div className="media-review">
      <StatusChip tone={checked ? "ok" : "warn"}>{checked ? `Checked${checkedBy ? ` by ${checkedBy}` : ""}` : "Not checked"}</StatusChip>
      <span className="media-review__acts">
        <Button size="small" type={editing ? "primary" : "text"} aria-pressed={editing} icon={<EditOutlined aria-hidden />}
          onClick={() => onEditing(!editing)}>
          {editing ? "Done correcting" : "Correct words"}
        </Button>
        <Button size="small" type="text" loading={patch.isPending}
          onClick={() => patch.mutate({ status: checked ? "candidate" : "checked" })}>
          {checked ? "Mark not checked" : "Mark as checked"}
        </Button>
      </span>
      {edits > 0 && <span className="media-review__state"><EditOutlined aria-hidden /> {edits} word{edits === 1 ? "" : "s"} corrected by hand</span>}
      {patch.error && <Alert type="error" showIcon banner title={(patch.error as Error).message} />}
    </div>
  );
}

/** One word being corrected in place: Enter saves, Escape cancels; a corrected word can be put back. */
export function WordEdit({ word, onSave, onCancel }: {
  word: TimedWord;
  onSave: (text: string) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState(word.text);
  return (
    <span className="media-word-edit">
      <Input size="small" autoFocus value={text} maxLength={100} aria-label={`Correct “${word.text}”`}
        style={{ width: Math.max(80, text.length * 9 + 24) }} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onSave(text);
          if (e.key === "Escape") onCancel();
        }} />
      <Button size="small" type="link" onClick={() => onSave(text)}>Save</Button>
      {word.heard !== undefined && (
        <Button size="small" type="link" onClick={() => onSave("")}>Put back “{word.heard}”</Button>
      )}
      <Button size="small" type="link" onClick={onCancel}>Cancel</Button>
    </span>
  );
}
