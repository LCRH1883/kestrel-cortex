import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiUrl } from "@caseorg/api-client/http";
import { submit } from "./data";
import { Dialog, Failure } from "./controls";
import { preciseTime, type Moment, type TranscriptLine, type TranscriptPage } from "./transcriptData";

export function TranscriptReview({ path, data, selection }: { path: string; data: TranscriptPage; selection?: Moment }) {
  const cache = useQueryClient();
  const [edit, setEdit] = useState<TranscriptLine>();
  const [machine, setMachine] = useState(false);
  const line = data.lines.find(l => l.start === selection?.start && l.end === selection.end);
  const save = useMutation({
    mutationFn: (fields: object) => submit(path + "/lines/" + edit!.id, "POST", fields),
    onSuccess: () => {
      setEdit(undefined);
      void cache.invalidateQueries({ predicate: q => q.queryKey.includes("transcript") });
    },
  });
  return <>
    <div className="compact-actions">
      <button className="secondary" disabled={!line} onClick={() => { save.reset(); setEdit(line); }}>Review selected line</button>
      <details className="provenance"><summary>Export transcript</summary>
        <p>All saved lines in this version, including any unfinished transcription.</p>
        <label className="check-line"><input type="checkbox" checked={machine} onChange={e => setMachine(e.target.checked)} />Machine text only</label>
        <div className="compact-actions">{["txt", "srt", "vtt"].map(type => <a key={type} download
          href={apiUrl(path + "/" + data.selected + "/export?type=" + type + (machine ? "&original=1" : ""))}>{type.toUpperCase()}</a>)}</div>
      </details>
    </div>
    {edit && <Dialog title={"Review line at " + preciseTime(edit.start)} busy={save.isPending} close={() => setEdit(undefined)}>
      <form onSubmit={e => {
        e.preventDefault();
        save.mutate({ ...Object.fromEntries(new FormData(e.currentTarget)), revision: edit.revision || 0 });
      }}>
        <p>Machine text · {edit.text}</p>
        <label>Speaker<input name="speaker" maxLength={100} defaultValue={edit.speaker || ""} list="speaker-labels" /></label>
        <datalist id="speaker-labels">{[...new Set(data.lines.map(l => l.speaker))].map(s => s && <option key={s} value={s} />)}</datalist>
        <label>Correction<textarea aria-label="Correction" name="correction" maxLength={4000} rows={4} defaultValue={edit.correction || ""} /></label>
        <p>Clear both fields to show only the original machine text.</p>
        {save.isError && <Failure error={save.error} />}
        <button className="primary" disabled={save.isPending}>Save review</button>
      </form>
    </Dialog>}
  </>;
}
