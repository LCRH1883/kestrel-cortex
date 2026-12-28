import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { submit } from "./data";
import { newEntityUrl, newRelationshipUrl } from "./entityData";
import { newTimelineUrl } from "./timelineData";

interface Answer {
  model: string; translation?: string;
  items?: { kind: "entity" | "relationship" | "event"; label: string; quote: string }[];
}

export function CitationAssistant({ id, original, anchor }: { id: number; original: number; anchor: number }) {
  const [task, setTask] = useState("suggest");
  const reply = useMutation({
    gcTime: 0,
    mutationFn: () => submit<Answer>(`investigations/${id}/citations/${anchor}/assist`, "POST", { task }),
  });
  const links = {
    entity: newEntityUrl(id, original, anchor),
    relationship: newRelationshipUrl(id, original, anchor),
    event: newTimelineUrl(id, { original, anchor }),
  };
  return <details className="provenance" onToggle={e => { if (!e.currentTarget.open) reply.reset(); }}>
    <summary>Local AI · suggestions and translation</summary>
    <p>Send only the quoted passage to Ollama on this computer. Requires Qwen 3.5 4B. Verify each answer against the original.</p>
    <div className="compact-actions">
      <label>Action<select value={task} disabled={reply.isPending} onChange={e => { setTask(e.target.value); reply.reset(); }}>
        <option value="suggest">Suggest entities, events and links</option>
        {["English", "Korean", "French", "Spanish", "Japanese", "Chinese"].map(lang =>
          <option value={lang} key={lang}>Translate to {lang}</option>)}
      </select></label>
      <button className="secondary" disabled={reply.isPending} onClick={() => reply.mutate()}>
        {reply.isPending ? "Reading passage…" : "Run locally"}
      </button>
    </div>
    {reply.isError && <Failure error={reply.error} />}
    {reply.data && <>
      <p className="muted">Unverified · {reply.data.model} · Citation {anchor} · No records saved</p>
      {reply.data.translation && <p className="preserve">{reply.data.translation}</p>}
      {reply.data.items?.length === 0 && <p>No suggestions with a matching quote.</p>}
      {reply.data.items?.map((item, i) => <div key={i}>
        <strong>{item.label}</strong><blockquote>{item.quote}</blockquote>
        <RefLink to={links[item.kind]}>New {item.kind} with citation {anchor}</RefLink>
      </div>)}
    </>}
  </details>;
}
