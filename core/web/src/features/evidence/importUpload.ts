import type { UploadFile } from "antd";
import { apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { importResult, mailImportResult, type ImportResult } from "./importQueue";

/** Proceeding value meaning "no proceeding yet": the file waits in the Evidence Inbox. */
export const INBOX = "inbox";

type Reader = (status: number, body: never) => ImportResult;

function upload(path: string, form: FormData, onProgress: (p: number) => void, read: Reader) {
  return new Promise<ImportResult>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl(path));
    xhr.responseType = "json";
    xhr.setRequestHeader("X-CSRFToken", csrfHeader());
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100));
    xhr.onload = () => {
      try {
        resolve(read(xhr.status, xhr.response as never));
      } catch (error) {
        reject(error);
      }
    };
    xhr.onerror = () => reject(new Error("Connection lost. Retry to check whether the file arrived."));
    xhr.send(form);
  });
}

function formWith(fields: Record<string, string>) {
  const form = new FormData();
  Object.entries(fields).forEach(([k, v]) => v && form.append(k, v));
  return form;
}

/** Uploads one file to POST /imports, reporting progress; the server's answer becomes an ImportResult. */
export function sendImport(file: File, fields: Record<string, string>, onProgress: (p: number) => void) {
  const form = formWith(fields);
  form.append("file", file);
  return upload("imports", form, onProgress, importResult as Reader);
}

/**
 * Uploads one saved email (.eml, .msg, .mbox) to POST /imports/mail-files, which reads it into Correspondence
 * straight away and records whose mailbox it came from (`custodian`). `proceeding` is "" for the Inbox.
 */
export function sendMailImport(
  file: File,
  requestId: string,
  fields: Record<string, string>,
  onProgress: (p: number) => void,
) {
  const form = formWith(fields);
  form.append("files", file, file.name);
  form.append("request_ids", requestId);
  return upload("imports/mail-files", form, onProgress, mailImportResult as Reader);
}

/** Browser files as antd upload rows, each with its own id. */
export function toUploadFiles(raw: File[]): UploadFile[] {
  return raw.map((file, idx) => ({
    uid: `drop-${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 8)}`,
    name: file.name,
    size: file.size,
    type: file.type,
    originFileObj: file as UploadFile["originFileObj"],
  }));
}

/** The fields the import form sends, besides the file. */
export const METHODS = [
  { value: "disclosure", label: "List of documents / disclosure" },
  { value: "own_records", label: "Own records" },
  { value: "filed", label: "Filed in court" },
  { value: "third_party", label: "From a third party" },
  { value: "public", label: "Public source" },
  { value: "other", label: "Other" },
];
