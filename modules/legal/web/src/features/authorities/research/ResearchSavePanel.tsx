import { CheckCircleOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input } from "antd";
import { useMemo, useState, type FormEvent } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { authorityUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import "./research.css";
import {
  researchError,
  saveDecision,
  type ExistingRef,
  type ResearchDocument,
  type ResearchHit,
  type ResearchSearchResponse,
  type SaveResponse,
} from "./types";
import { readSearch, useSettings, useSearch, useDocument } from "./researchParts";

export function ResearchSavePanel({ code, params }: { code: string; params: URLSearchParams }) {
  const citation = params.get("doc") || params.get("sel") || "";
  const p = useMemo(() => readSearch(params), [params]);
  // Read from the cache only (enabled: false, so no request): the hit from the results, else the open document.
  const hit = useSearch(code, p, false).data?.results.find((h) => h.citation === citation);
  const doc = useDocument(code, citation, false).data?.pages[0];
  const settings = useSettings();
  if (!settings.data?.a2aj_enabled) return <p className="u5-hint">Turn on case-law search to find and save decisions.</p>;
  if (!citation) return <p className="u5-hint">Select a result to save it to your authorities.</p>;
  const info: Pick<ResearchHit, "name" | "citation" | "court" | "date" | "existing"> | undefined = hit ?? doc;
  return <SaveForm key={citation} code={code} citation={citation} info={info} />;
}

function SaveForm({
  code,
  citation,
  info,
}: {
  code: string;
  citation: string;
  info?: Pick<ResearchHit, "name" | "citation" | "court" | "date" | "existing">;
}) {
  const qc = useQueryClient();
  const [caseNote, setCaseNote] = useState("");
  const [general, setGeneral] = useState("");
  const [importCopy, setImportCopy] = useState(true);
  const [done, setDone] = useState<(SaveResponse & { noted: boolean }) | null>(null);
  const existing = info?.existing ?? null;

  const save = useMutation({
    mutationFn: () =>
      saveDecision(code, {
        citation,
        case_note: caseNote.trim() || undefined,
        general_notes: existing ? undefined : general.trim() || undefined,
        import_copy: existing ? undefined : importCopy,
      }),
    onSuccess: (r) => {
      setDone({ ...r, noted: !!caseNote.trim() });
      setCaseNote("");
      setGeneral("");
      const ref: ExistingRef = { id: r.authority.id, citation: r.authority.neutral_citation || citation };
      qc.setQueryData(["authority", code, r.authority.id], r.authority);
      qc.invalidateQueries({ queryKey: ["authorities", code] });
      // Mark the decision saved in the cached results and reader (no new request to A2AJ).
      qc.setQueriesData<ResearchSearchResponse>({ queryKey: ["research-search", code] }, (old) =>
        old ? { ...old, results: old.results.map((h) => (h.citation === citation ? { ...h, existing: ref } : h)) } : old,
      );
      qc.setQueryData<InfiniteData<ResearchDocument, number>>(["research-doc", code, citation], (old) =>
        old ? { ...old, pages: old.pages.map((pg) => ({ ...pg, existing: ref })) } : old,
      );
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setDone(null);
    save.mutate();
  }

  return (
    <>
      <div className="au-detail-head">
        <div className="au-name">{info?.name ?? citation}</div>
        <div className="mono muted">{citation}</div>
        {info && (info.court || info.date) && (
          <div className="au-sub">
            {[info.court, formatDate(info.date)].filter(Boolean).join(" · ")}
          </div>
        )}
      </div>
      {done && (
        <div className="rs-done" role="status">
          <CheckCircleOutlined aria-hidden />{" "}
          <span>
            <b>{done.already_saved ? (done.noted ? "Already saved, note added" : "Already saved") : "Saved"}</b>
            {done.imported_label && (
              <>
                {" "}
                · imported copy <span className="mono">{done.imported_label}</span>
              </>
            )}
            <br />
            <RefLink to={authorityUrl(code, done.authority.id)} title="Open the authority in Law">
              Open <i>{done.authority.style_of_cause}</i>
            </RefLink>
          </span>
        </div>
      )}
      <PanelSection title="Save to authorities">
        {existing && !done && (
          <p className="rs-existing">
            <CheckCircleOutlined aria-hidden /> Already saved as{" "}
            <RefLink to={authorityUrl(code, existing.id)} title="Open the authority">
              <span className="mono">{existing.citation}</span>
            </RefLink>
            . Saving adds the case note only.
          </p>
        )}
        <form className="u5-form rs-save" onSubmit={submit}>
          <label className="au-paste-label" htmlFor="rs-case-note">
            Notes for this case
          </label>
          <div className="au-sub">
            Only visible in <span className="mono">{code}</span>
          </div>
          <Input.TextArea
            id="rs-case-note"
            autoSize={{ minRows: 3, maxRows: 10 }}
            maxLength={20000}
            value={caseNote}
            onChange={(e) => setCaseNote(e.target.value)}
            placeholder={`Why this decision matters in ${code}`}
          />
          <label className="au-paste-label rs-gap-top" htmlFor="rs-general">
            General notes, shared across all cases
          </label>
          <Input.TextArea
            id="rs-general"
            autoSize={{ minRows: 2, maxRows: 8 }}
            maxLength={20000}
            value={general}
            disabled={!!existing}
            onChange={(e) => setGeneral(e.target.value)}
            placeholder={existing ? "Edit general notes on the saved authority" : "What the decision stands for"}
          />
          <Checkbox
            checked={!!existing ? false : importCopy}
            disabled={!!existing}
            onChange={(e) => setImportCopy(e.target.checked)}
            className="rs-gap-top"
          >
            Import a copy so I can pin paragraphs
          </Checkbox>
          {!existing && importCopy && (
            <div className="au-ext-hint">Adds the unofficial text to {code}'s evidence as a Markdown file.</div>
          )}
          {save.isError && <Alert type="error" showIcon title={researchError(save.error)} className="rs-gap-top" />}
          <div className="u5-form-actions rs-gap-top">
            <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!!existing && !caseNote.trim()}>
              {existing ? "Add note" : "Save"}
            </Button>
          </div>
        </form>
      </PanelSection>
    </>
  );
}
