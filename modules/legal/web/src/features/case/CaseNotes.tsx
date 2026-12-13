import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Input } from "antd";
import { useState } from "react";
import { ApiError, api, type Proceeding } from "@caseorg/api-client/api";

/** Case notes: free notes about the case as a whole. Private work product; saved on their own. */
export function CaseNotes({ proceeding: p }: { proceeding: Proceeding }) {
  const [notes, setNotes] = useState(p.notes);
  const [error, setError] = useState<string | null>(null);
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const save = useMutation({
    mutationFn: () =>
      api<Proceeding>(`proceedings/${encodeURIComponent(p.code)}`, { method: "PATCH", body: JSON.stringify({ notes }) }),
    onSuccess: async (saved) => {
      setError(null);
      qc.setQueryData(["proceeding", saved.code], saved);
      await qc.invalidateQueries({ queryKey: ["proceedings"] });
      message.success("Notes saved");
    },
    onError: (err) => setError(err instanceof ApiError ? err.message : "Could not save the notes."),
  });
  const changed = notes !== p.notes;
  return (
    <>
      <h1 className="case-title">Case notes</h1>
      <p className="case-sub">Notes about the case as a whole. They stay in the app: private work product.</p>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      <Input.TextArea
        aria-label="Case notes"
        autoSize={{ minRows: 8, maxRows: 30 }}
        value={notes}
        onChange={(e) => setNotes(e.target.value)}
      />
      <Button type="primary" size="small" style={{ marginTop: 8 }} disabled={!changed} loading={save.isPending} onClick={() => save.mutate()}>
        Save notes
      </Button>
    </>
  );
}
