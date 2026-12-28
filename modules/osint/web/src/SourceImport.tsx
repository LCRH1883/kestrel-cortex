import { useRef, useEffect, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { Dialog, Failure } from "./controls";
import { originalUrl, type Original } from "./evidenceData";
import { ArchiveFields, CaptureFields, CaptureInstructions, CsvFields } from "./ImportPreview";
import { importPath, previewFile, type Dataset, type ImportKind, type ReviewedFile } from "./importData";

const labels = {
  browser: { title: "Browser capture", file: "Capture file", accept: ".osintcapture", save: "Save browser capture" },
  dataset: { title: "Import public records CSV", file: "CSV file", accept: ".csv,text/csv", save: "Import dataset" },
  wacz: { title: "Import WACZ archive", file: "WACZ file", accept: ".wacz,application/wacz", save: "Import archive" },
};

export function SourceImport({ id, kind, previous, priorDataset, close, suppliedFile, onSaved, destination }: {
  id: number; kind: ImportKind; previous?: Original; priorDataset?: Dataset; close: () => void; suppliedFile?: File; onSaved?: () => void; destination?: string;
}) {
  const cache = useQueryClient();
  const navigate = useNavigate();
  const request = useRef<string | null>(null);
  const preview = useMutation({ gcTime: 0, mutationFn: (file: File) => previewFile(id, kind, file) });
  const started = useRef<File | null>(null);
  const loadPreview = preview.mutate;
  useEffect(() => {
    if (suppliedFile && started.current !== suppliedFile) { started.current = suppliedFile; loadPreview(suppliedFile); }
  }, [suppliedFile, loadPreview]);
  const save = useMutation({ gcTime: 0, mutationFn: (form: FormData) => api<{ id: number }>(importPath(id, kind), { method: "POST", body: form }),
    onSuccess: receipt => {
      onSaved?.();
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
      navigate(originalUrl(id, receipt.id), { replace: true });
    },
  });
  function preserve(event: FormEvent<HTMLFormElement>, reviewed: ReviewedFile) {
    event.preventDefault();
    request.current ??= crypto.randomUUID();
    const form = new FormData(event.currentTarget);
    for (const [key, value] of Array.from(form.entries())) if (value === "") form.delete(key);
    form.set("file", reviewed.file); form.set("request_id", request.current); form.set("preview_sha256", reviewed.preview.sha256);
    if (previous) form.set("previous", String(previous.id));
    save.mutate(form);
  }
  const label = labels[kind];
  return <Dialog title={label.title} close={close} busy={save.isPending}>
    {destination && <p className="metadata">Investigation · {destination}</p>}
    {kind === "browser" && !suppliedFile && <CaptureInstructions />}
    {suppliedFile ? <div className="import-file"><strong>{suppliedFile.name}</strong>{preview.isError && <button className="secondary" onClick={() => preview.mutate(suppliedFile)}>Retry preview</button>}</div>
      : <label>{label.file}<input type="file" accept={label.accept}
        disabled={preview.isPending || save.isPending} onChange={e => { request.current = null; preview.reset(); save.reset(); const file = e.target.files?.[0]; if (file) preview.mutate(file); }} /></label>}
    {kind === "dataset" && !preview.data && <p className="field-hint">Choose a UTF-8 CSV with a header row, up to 8 MiB.</p>}
    {kind === "wacz" && !preview.data && <p className="field-hint">Choose a WACZ 1.x archive up to 32 MiB.</p>}
    {preview.isPending && <p role="status">Reading file…</p>}
    {preview.isError && <Failure error={preview.error} retry={suppliedFile ? undefined : () => { if (preview.variables) preview.mutate(preview.variables); }} />}
    {preview.data && <form onSubmit={e => preserve(e, preview.data)} onChange={() => { request.current = null; save.reset(); }}>
      <fieldset disabled={save.isPending} className="plain-fields">
        {preview.data.kind === "browser" ? <CaptureFields preview={preview.data.preview} previous={previous} />
          : preview.data.kind === "wacz" ? <ArchiveFields preview={preview.data.preview} filename={preview.data.file.name} previous={previous} />
          : <CsvFields preview={preview.data.preview} name={preview.data.file.name} previous={previous} priorDataset={priorDataset} />}
      </fieldset>
      {save.isError && <Failure error={save.error} />}
      <footer className="form-actions"><button type="button" className="secondary" disabled={save.isPending} onClick={close}>Cancel</button>
        <button type="submit" className="primary" disabled={save.isPending}>{save.isPending ? "Saving…" : label.save}</button></footer>
    </form>}
  </Dialog>;
}
