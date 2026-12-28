import { useEffect, useRef, type ReactNode } from "react";
import { ApiError } from "@caseorg/api-client/http";
import { CloseOutlined } from "@caseorg/ui/icons";

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  const fields = error instanceof ApiError && error.status === 400
    ? Object.entries(error.data ?? {}).filter(([, messages]) => Array.isArray(messages)) : [];
  return (
    <div className="failure" role="alert">
      {fields.length ? <ul>{fields.map(([field, messages]) =>
        <li key={field}>{field === "non_field_errors" ? "" : `${field}: `}{(messages as string[]).join(" ")}</li>)}</ul>
        : error instanceof Error ? error.message : "The request could not be completed."}
      {retry && <button type="button" className="quiet" onClick={retry}>Try again</button>}
    </div>
  );
}

export function Dialog({ title, children, close, busy }: {
  title: string; children: ReactNode; close: () => void; busy: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog className="editor-dialog" ref={ref} aria-labelledby="dialog-title"
      onCancel={(event) => { event.preventDefault(); if (!busy) close(); }}>
      <header><h2 id="dialog-title">{title}</h2>
        <button type="button" className="icon-button" aria-label="Close" onClick={close} disabled={busy}><CloseOutlined /></button>
      </header>
      {children}
    </dialog>
  );
}

export function FormActions({ busy, close, action }: { busy: boolean; close: () => void; action: string }) {
  return <footer className="form-actions">
    <button type="button" className="secondary" onClick={close} disabled={busy}>Cancel</button>
    <button type="submit" className="primary" disabled={busy}>{busy ? "Saving…" : action}</button>
  </footer>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><h3>{title}</h3>{children && <p>{children}</p>}</div>;
}
