import { CheckCircleOutlined, ExportOutlined, FileTextOutlined } from "@caseorg/ui/icons";
import { useMutation } from "@tanstack/react-query";
import { Alert, Button, Input, Popconfirm, Radio } from "antd";
import { useMemo, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { PanelSection } from "@caseorg/ui/shell/parts";
import "./research.css";
import { researchError } from "./types";
import { clearCitingReview, saveCitingReview, TREATMENTS, type CitingRow, type Treatment } from "./treatmentTypes";
import { readQuery, useTreatment, day, useRefreshTreatment, search, NewMark, AppealMark } from "./treatmentParts";

export function TreatmentReviewPanel({
  code,
  authorityId,
  params,
}: {
  code: string;
  authorityId: number;
  params: URLSearchParams;
}) {
  const citation = params.get("tsel") ?? "";
  const q = useMemo(() => readQuery(params), [params]);
  const data = useTreatment(code, authorityId, q);
  // Kept after a save, so the case stays here when the filter (e.g. "Unreviewed") drops it from the list.
  const [saved, setSaved] = useState<CitingRow | null>(null);
  if (!citation) return <p className="u5-hint">Select a citing case in the list to record how it treated this authority.</p>;
  const row = data.data?.citing.find((r) => r.citation === citation) ?? (saved?.citation === citation ? saved : undefined);
  if (!row && data.isPending) return <p className="u5-hint">Loading…</p>;
  if (!row)
    return (
      <p className="u5-hint">
        <span className="mono">{citation}</span> is not in the list shown. Change the filters to find it.
      </p>
    );
  return (
    <ReviewForm
      key={row.citation}
      code={code}
      authorityId={authorityId}
      row={row}
      params={params}
      onSaved={setSaved}
    />
  );
}

function ReviewForm({
  code,
  authorityId,
  row,
  params,
  onSaved,
}: {
  code: string;
  authorityId: number;
  row: CitingRow;
  params: URLSearchParams;
  onSaved: (r: CitingRow | null) => void;
}) {
  const refresh = useRefreshTreatment(code, authorityId);
  const [treatment, setTreatment] = useState<Treatment | undefined>(row.review?.treatment);
  const [note, setNote] = useState(row.review?.note ?? "");
  const [done, setDone] = useState<"saved" | "cleared" | null>(null);

  const save = useMutation({
    mutationFn: () => saveCitingReview(code, authorityId, { citation: row.citation, treatment: treatment!, note: note.trim() }),
    onSuccess: (r) => {
      onSaved(r);
      setDone("saved");
      refresh();
    },
  });
  const clear = useMutation({
    mutationFn: () => clearCitingReview(code, authorityId, row.citation),
    onSuccess: () => {
      onSaved({ ...row, review: null });
      setTreatment(undefined);
      setNote("");
      setDone("cleared");
      refresh();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!treatment) return;
    setDone(null);
    save.mutate();
  }

  const error = save.error ?? clear.error;
  return (
    <>
      <div className="au-detail-head">
        <div className="au-name mono">{row.citation}</div>
        <div className="muted">{[row.court || row.court_code, row.year].filter(Boolean).join(" · ")}</div>
        {(row.is_new || row.higher_or_same_court_appeal_hint) && (
          <div className="tr-marks">
            {row.is_new && <NewMark />}
            {row.higher_or_same_court_appeal_hint && <AppealMark />}
          </div>
        )}
        <div className="rs-doc-links">
          <Link to={search(params, { tdoc: row.citation })} className="rs-ext">
            <FileTextOutlined aria-hidden /> Read the decision
          </Link>
          {row.canlii_url && (
            <a href={row.canlii_url} target="_blank" rel="noopener noreferrer" title={row.canlii_url} className="rs-ext">
              <ExportOutlined aria-hidden /> Open on CanLII
            </a>
          )}
        </div>
      </div>
      {done && (
        <div className="rs-done" role="status">
          <CheckCircleOutlined aria-hidden /> <b>{done === "saved" ? "Saved" : "Cleared"}</b>
        </div>
      )}
      <PanelSection title="Treatment">
        {row.review && (
          <div className="au-sub">
            Recorded{row.review.reviewed_by ? ` by ${row.review.reviewed_by}` : ""}
            {row.review.reviewed_at && (
              <>
                {" "}
                on <span className="num">{day(row.review.reviewed_at)}</span>
              </>
            )}
          </div>
        )}
        <form className="u5-form" onSubmit={submit}>
          <Radio.Group
            className="tr-choices"
            aria-label="How this case treated the authority"
            value={treatment}
            onChange={(e) => setTreatment(e.target.value as Treatment)}
          >
            {TREATMENTS.map((t) => (
              <Radio key={t.value} value={t.value} className="tr-choice">
                <span className="u5-flag">
                  <span className={`dot ${t.dot}`} aria-hidden />
                  {t.label}
                </span>
                <span className="tr-def">{t.help}</span>
              </Radio>
            ))}
          </Radio.Group>
          <label className="au-paste-label rs-gap-top" htmlFor="tr-note">
            Note
          </label>
          <div className="au-sub">Shared across all cases. About the law, not this case's strategy.</div>
          <Input.TextArea
            id="tr-note"
            autoSize={{ minRows: 2, maxRows: 8 }}
            maxLength={20000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Paragraph and how the decision was applied"
          />
          {error && <Alert type="error" showIcon title={researchError(error)} className="rs-gap-top" />}
          <div className="u5-form-actions rs-gap-top">
            <Button type="primary" htmlType="submit" loading={save.isPending} disabled={!treatment}>
              Save
            </Button>
            {row.review && (
              <Popconfirm
                title="Clear the recorded treatment?"
                description="Removes the treatment and note for every case."
                okText="Clear"
                onConfirm={() => clear.mutate()}
              >
                <Button loading={clear.isPending}>Clear</Button>
              </Popconfirm>
            )}
          </div>
        </form>
      </PanelSection>
    </>
  );
}
