import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@caseorg/api-client/http";
import { PaperClipOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { fileSize, originalUrl, originalsKey, originalsPath, type Original } from "./evidenceData";

interface Attachment {
  part: string; filename: string; size: number | null; message: boolean; exact: boolean; note: string; saved: number | null;
}

export const isEmail = (file: Original) => file.kind === "file" && /\.(eml|msg)$/i.test(file.filename);

export function EmailAttachments({ id, original }: { id: number; original: number }) {
  const client = useQueryClient();
  const path = `${originalsPath(id)}/${original}/attachments`;
  const key = [...originalsKey(id), original, "attachments"];
  const [saving, setSaving] = useState("");
  const list = useQuery({ queryKey: key,
    queryFn: ({ signal }) => api<{ attachments: Attachment[]; unreadable: string }>(path, { signal }) });
  const save = useMutation({
    mutationFn: async (items: Attachment[]) => {
      // One at a time: each is read out of the email and checked before it is preserved.
      for (const item of items) {
        setSaving(item.part);
        await submit<Original>(path, "POST", { part: item.part });
      }
    },
    onSettled: () => {
      setSaving("");
      void client.invalidateQueries({ queryKey: ["investigations", id] });
    },
  });
  if (list.isPending) return <p role="status">Checking for attachments…</p>;
  if (list.isError) return <Failure error={list.error} retry={() => void list.refetch()} />;
  const { attachments } = list.data;
  if (!attachments.length) return null;
  const open = attachments.filter(item => !item.saved && item.size !== null);
  return <section className="text-section">
    <div className="section-heading"><h2>Attachments</h2>
      {open.length > 1 && <button type="button" className="secondary" disabled={save.isPending} onClick={() => save.mutate(open)}>
        Save all {open.length} as evidence</button>}</div>
    <p className="muted">Each one is saved as its own original, linked to this email. Sharing in reports stays off until you allow it.</p>
    <ul className="citation-list">{attachments.map(item => <li key={item.part}>
      <div className="section-heading"><div><PaperClipOutlined /> <strong>{item.filename}</strong>
        <span className="row-meta"> {item.message ? "Attached email · " : ""}{item.size === null ? "" : fileSize(item.size)}</span></div>
        {item.saved ? <RefLink to={originalUrl(id, item.saved)}>Open saved original</RefLink> :
          item.size !== null && <button type="button" className="secondary" disabled={save.isPending} aria-label={`Save ${item.filename} as evidence`}
            onClick={() => save.mutate([item])}>{saving === item.part ? "Saving…" : "Save as evidence"}</button>}</div>
      {(!item.exact || item.size === null) && item.note && <p className="muted">{item.note}</p>}
    </li>)}</ul>
    {save.isError && <Failure error={save.error} />}
  </section>;
}
