import { UploadOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Button, Input, Radio, Select } from "antd";
import { useRef, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { JURISDICTIONS, previewSavedPage, uploadSavedPage, type Jurisdiction, type UploadForm } from "./api";
import { SavedPagePreview } from "./SavedPagePreview";
import { failureOutcome, OutcomeLine, useInvalidateLegislation, type ImportOutcome } from "./provincialImport";

const PROVINCES = JURISDICTIONS.filter((j) => j.value !== "ca").map((j) => ({ value: j.value, label: j.name }));
const ACCEPT = ".html,.htm,.xml";
const MAX_BYTES = 20 * 1024 * 1024;

export function UploadSavedPage({ code, defaultJurisdiction }: { code: string; defaultJurisdiction: Jurisdiction }) {
  const invalidate = useInvalidateLegislation();
  const [jur, setJur] = useState<Jurisdiction>(defaultJurisdiction === "ca" ? "ab" : defaultJurisdiction);
  const [kind, setKind] = useState<"act" | "regulation">("act");
  const [title, setTitle] = useState("");
  const [citation, setCitation] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0);
  const [outcome, setOutcome] = useState<ImportOutcome | null>(null);

  const previewButton = useRef<HTMLButtonElement>(null);
  const tooBig = !!file && file.size > MAX_BYTES;
  const badType = !!file && !/\.(html?|xml)$/i.test(file.name);
  const urlOk = !url.trim() || /^https?:\/\/[^\s]+$/.test(url.trim());
  const ready = !!file && !tooBig && !badType && !!title.trim() && !!citation.trim() && urlOk;

  const preview = useMutation({
    mutationFn: previewSavedPage,
    onMutate: () => setOutcome(null),
    onError: (e) => setOutcome(failureOutcome(e, "the page")),
  });
  const edit = () => {
    preview.reset();
    requestAnimationFrame(() => previewButton.current?.focus());
  };
  const up = useMutation({
    mutationFn: ({ form, key }: { form: UploadForm; key: string }) => uploadSavedPage(form, key),
    onMutate: () => setOutcome(null),
    onSuccess: (i) => {
      setOutcome({ kind: "ok", instrument: i });
      preview.reset();
      setTitle("");
      setCitation("");
      setUrl("");
      setFile(null);
      setFileKey((n) => n + 1);
      invalidate();
    },
    onError: (e) => {
      setOutcome(failureOutcome(e, "the page"));
      edit();
    },
  });
  const review = preview.data;
  const form = preview.variables;

  return (
    <PanelSection title="Import a saved page">
      <div className="lg-upload">
        <div hidden={!!review}>
          <p className="lg-small">For a provincial law you saved in your browser.</p>
          <details className="lg-more">
            <summary>How to save the page</summary>
            <p>
              Open the law on the official site and save the page as HTML (File › Save Page As…, “Web Page, HTML only”), then choose
              it here. The preview shows how the app split the page. You decide whether to save it.
            </p>
          </details>
          <form
            onChange={() => setOutcome(null)}
            onSubmit={(e) => {
              e.preventDefault();
              if (file && ready && !preview.isPending && !review)
                preview.mutate({ jurisdiction: jur, kind, title: title.trim(), citation: citation.trim(), official_url: url.trim(), file });
            }}
          >
            <label className="lg-field">
              <span>Jurisdiction</span>
              <Select
                value={jur}
                disabled={preview.isPending}
                onChange={(v) => { setJur(v); setOutcome(null); }}
                options={PROVINCES}
              />
            </label>
            <div className="lg-field">
              <span>Type</span>
              <Radio.Group
                aria-label="Kind"
                disabled={preview.isPending}
                value={kind}
                onChange={(e) => setKind(e.target.value as "act" | "regulation")}
                options={[
                  { value: "act", label: "Act" },
                  { value: "regulation", label: "Regulation" },
                ]}
              />
            </div>
            <label className="lg-field">
              <span>Title</span>
              <Input disabled={preview.isPending} maxLength={500} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Limitations Act" />
            </label>
            <label className="lg-field">
              <span>Citation</span>
              <Input disabled={preview.isPending} maxLength={200} value={citation} onChange={(e) => setCitation(e.target.value)} placeholder="Statute citation" />
            </label>
            <label className="lg-field">
              <span>Official address</span>
              <Input
                value={url}
                maxLength={300}
                disabled={preview.isPending}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://…"
                status={urlOk ? undefined : "error"}
              />
            </label>
            {!urlOk && <p className="lg-small lg-field-error">The address must start with https:// or http://.</p>}
            <label className="lg-field">
              <span>File</span>
              <input key={fileKey} type="file" disabled={preview.isPending} accept={ACCEPT} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            </label>
            {tooBig && <p className="lg-small lg-field-error">The file is larger than 20 MB.</p>}
            {badType && <p className="lg-small lg-field-error">Choose a saved page (.html, .htm or .xml).</p>}
            <div className="u5-form-actions">
              <Button ref={previewButton} type="primary" htmlType="submit" disabled={!ready || preview.isPending} aria-busy={preview.isPending}>
                {preview.isPending ? "Reading page…" : "Preview sections"}
              </Button>
            </div>
          </form>
        </div>
        {review && form && (
          <div className="lg-upload-step" tabIndex={-1} ref={focusPreview}>
            <SavedPagePreview review={review} form={form} />
            <div className="u5-form-actions">
              <Button disabled={up.isPending} onClick={edit}>Edit details</Button>
              <Button
                type="primary"
                icon={<UploadOutlined aria-hidden />}
                loading={up.isPending}
                onClick={() => up.mutate({ form, key: review.preview_key })}
              >
                {review.existing_id == null ? "Import law" : "Update law"}
              </Button>
            </div>
          </div>
        )}
        {outcome && <OutcomeLine code={code} outcome={outcome} />}
      </div>
    </PanelSection>
  );
}

function focusPreview(element: HTMLDivElement | null) {
  element?.focus();
}
