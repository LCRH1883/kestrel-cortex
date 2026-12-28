import { useRef, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { Dialog, Failure, FormActions } from "./controls";
import { originalUrl, originalsKey, originalsPath, uploadLimit, type Original } from "./evidenceData";
import { reviewKey } from "./reviewData";

function tooLarge(file?: File) {
  const limit = uploadLimit(file?.name ?? "");
  return file && file.size > limit ? `Choose a file of ${limit > 32 * 1024 * 1024 ? "1 GiB" : "32 MiB"} or smaller.` : "";
}

export function OriginalImport({ id, previous, reference, close }: {
  id: number; previous?: Original; reference?: number; close: () => void;
}) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const request = useRef<string | null>(null);
  const save = useMutation({
    mutationFn: (data: FormData) => api<Original>(originalsPath(id), { method: "POST", body: data }),
    onSuccess: (original) => {
      void client.invalidateQueries({ queryKey: originalsKey(id) });
      void client.invalidateQueries({ queryKey: reviewKey(id) });
      navigate(originalUrl(id, original.id), { replace: true });
    },
  });
  function importFile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    request.current ??= crypto.randomUUID();
    form.set("request_id", request.current);
    if (previous) form.set("previous", String(previous.id));
    if (reference) form.set("source_reference", String(reference));
    for (const name of ["observed_at", "published_at"]) {
      const value = String(form.get(name) || "");
      if (value) form.set(name, new Date(value).toISOString()); else form.delete(name);
    }
    save.mutate(form);
  }
  return <Dialog title={previous ? "Save another capture" : "Save original file"} close={close} busy={save.isPending}>
    <form onSubmit={importFile} onChange={() => { request.current = null; save.reset(); }}>
      <fieldset disabled={save.isPending} className="plain-fields">
        <label>Original file<input name="file" type="file" required aria-describedby="file-limit"
          onChange={(e) => e.currentTarget.setCustomValidity(tooLarge(e.currentTarget.files?.[0]))} /></label>
        <p className="field-hint" id="file-limit">Up to 32 MiB, or 1 GiB for audio and video. The original bytes are preserved. Text is read from PDF, Word (.docx), Excel (.xlsx), email (.eml, .msg), web and text files.</p>
        <label>Title (optional)<input name="title" maxLength={240} defaultValue={previous?.title} /></label>
        <label>Source URL (optional)<input name="url" type="url" maxLength={2048} defaultValue={previous?.url} placeholder="https://" /></label>
        <details className="capture-details"><summary>Capture details</summary>
          <label>Publisher<input name="publisher" maxLength={240} defaultValue={previous?.publisher} /></label>
          <label>Published at<input name="published_at" type="datetime-local" /></label>
          <label>Observed at<input name="observed_at" type="datetime-local" /></label>
          <label>Capture limitations<textarea name="limitations" maxLength={4000} rows={2} placeholder="Missing pages, cropped content or other gaps" /></label>
        </details>
      </fieldset>
      {save.isError && <Failure error={save.error} />}
      <FormActions action="Preserve file" close={close} busy={save.isPending} />
    </form>
  </Dialog>;
}
