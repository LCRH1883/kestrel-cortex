import { CheckOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, App as AntApp, Button, Checkbox, Modal, Radio, Space, Spin } from "antd";
import { useMemo, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import {
  answersKey,
  FACT_STANCES,
  intakeApi,
  RELIEF_STANCES,
  type Answers,
  type FactStance,
  type ReliefStance,
} from "./api";

const MERGED_DIFFER = "Two merged records of this person hold different answers. Clear the one shown to see the other.";
const CLEAR = "clear";

/**
 * The worksheet a response is built from: each fact paragraph of the served pleading answered Admitted,
 * Denied or Outside knowledge, and each item of relief Consents, Opposes or No position. Answers are saved
 * as they are chosen; "Rebuild the draft" writes them into the Word draft as a new revision.
 */
export function AnswersModal({ code, draftId, title, onClose }: { code: string; draftId: number | null; title: string; onClose: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [ticked, setTicked] = useState<number[]>([]);
  const [reliefTicked, setReliefTicked] = useState<number[]>([]);
  const open = draftId !== null;
  const key = answersKey(code, draftId ?? 0);
  const answers = useQuery({ queryKey: key, queryFn: () => intakeApi.answers(code, draftId!), enabled: open });
  const fail = (err: unknown) => message.error(err instanceof ApiError ? err.message : "Something went wrong.");
  const saved = (data: Answers) => {
    qc.setQueryData(key, data);
    // Answers set claim positions, paragraph responses and relief, shown elsewhere too.
    void refreshCase(qc, code, "answers");
  };

  const facts = useMutation({
    mutationFn: ({ ids, stance }: { ids: number[]; stance: FactStance | "" }) => intakeApi.answerParagraphs(code, draftId!, ids, stance),
    onSuccess: (data) => {
      saved(data);
      setTicked([]);
    },
    onError: fail,
  });
  const relief = useMutation({
    mutationFn: ({ id, stance }: { id: number; stance: ReliefStance | "" }) => intakeApi.answerRelief(code, draftId!, id, stance),
    onSuccess: saved,
    onError: fail,
  });
  const takeRelief = useMutation({
    mutationFn: (ids: number[]) => intakeApi.reliefFromParagraphs(code, draftId!, ids),
    onSuccess: (data) => {
      saved(data);
      setReliefTicked([]);
      message.success("Recorded as relief items.");
    },
    onError: fail,
  });
  const rebuild = useMutation({
    mutationFn: () => intakeApi.rebuild(code, draftId!),
    onSuccess: async () => {
      await refreshCase(qc, code, "pleadings");
      message.success("Draft rebuilt as a new revision.");
    },
    onError: fail,
  });

  const data = answers.data;
  const groups = useMemo(() => {
    const byPart = new Map<string, Answers["paragraphs"]>();
    for (const row of data?.paragraphs ?? []) {
      if (row.kind !== "facts") continue;
      byPart.set(row.part, [...(byPart.get(row.part) ?? []), row]);
    }
    return [...byPart.entries()];
  }, [data]);
  const reliefParas = (data?.paragraphs ?? []).filter((r) => r.kind === "relief");
  const locked = !!data?.filed;

  return (
    <Modal
      open={open}
      title={`Answer the claim · ${title}`}
      onCancel={onClose}
      width={980}
      destroyOnHidden
      footer={
        <Space>
          <Button onClick={onClose}>Close</Button>
          <Button type="primary" disabled={locked} loading={rebuild.isPending} onClick={() => rebuild.mutate()}>
            Rebuild the draft
          </Button>
        </Space>
      }
    >
      {answers.isPending && <Spin />}
      {answers.isError && <Alert type="error" showIcon title="Couldn't load the answers." />}
      {data && (
        <div className="case-answers">
          <p className="case-sub">
            For {data.parties.map((x) => x.name).join(", ")} · facts answered {data.counts.facts_answered} of {data.counts.facts} · relief
            answered {data.counts.relief_answered} of {data.counts.relief}
            {locked && " · filed: answers are kept as filed"}
          </p>
          {data.paragraphs.length === 0 && (
            <Alert
              type="warning"
              showIcon
              title="The served pleading's paragraphs aren't recorded yet."
              description="Open it under Court case → Documents and use Find paragraphs (or Run OCR first if its text can't be read)."
            />
          )}

          {groups.map(([part, rows]) => (
            <section key={part}>
              <div className="case-answers-head">
                <h3 className="case-h">{part || "Paragraphs"}</h3>
                <Checkbox
                  disabled={locked}
                  checked={rows.every((r) => ticked.includes(r.id))}
                  indeterminate={rows.some((r) => ticked.includes(r.id)) && !rows.every((r) => ticked.includes(r.id))}
                  onChange={(e) => setTicked((t) => (e.target.checked ? [...new Set([...t, ...rows.map((r) => r.id)])] : t.filter((id) => !rows.some((r) => r.id === id))))}
                >
                  Tick all
                </Checkbox>
              </div>
              {rows.map((row) => (
                <div key={row.id} className="case-answer-row">
                  <Checkbox
                    disabled={locked}
                    checked={ticked.includes(row.id)}
                    onChange={(e) => setTicked((t) => (e.target.checked ? [...t, row.id] : t.filter((id) => id !== row.id)))}
                    aria-label={`Tick paragraph ${row.label}`}
                  />
                  <div className="case-answer-text">
                    <strong>{row.label}.</strong> {row.text}
                    {row.claims.length > 0 && <div className="case-missing">Linked to {row.claims.join(", ")}</div>}
                    {row.stance === "mixed" && <div className="case-missing">The responding parties answer this differently.</div>}
                    {row.to_check && <div className="case-missing">An answer is recorded but not checked. Choose it again to confirm it.</div>}
                    {row.merged_differ && <div className="case-missing">{MERGED_DIFFER}</div>}
                  </div>
                  <Radio.Group
                    aria-label={`Answer to paragraph ${row.label}`}
                    disabled={locked}
                    value={row.stance && row.stance !== "mixed" ? row.stance : CLEAR}
                    onChange={(e) => facts.mutate({ ids: [row.id], stance: e.target.value === CLEAR ? "" : (e.target.value as FactStance) })}
                    options={[...FACT_STANCES, { value: CLEAR, label: "Not answered" }]}
                  />
                </div>
              ))}
            </section>
          ))}

          {ticked.length > 0 && (
            <div className="case-answers-bulk">
              <span>{ticked.length} ticked:</span>
              {FACT_STANCES.map((s) => (
                <Button key={s.value} size="small" loading={facts.isPending} onClick={() => facts.mutate({ ids: ticked, stance: s.value })}>
                  {s.label}
                </Button>
              ))}
              <Button size="small" onClick={() => facts.mutate({ ids: ticked, stance: "" })}>
                Clear
              </Button>
            </div>
          )}

          <h3 className="case-h">Relief sought</h3>
          {reliefParas.length > 0 && (
            <>
              <div className="case-missing">From the pleading's relief part: tick paragraphs to record them as relief items you can answer.</div>
              {reliefParas.map((row) => (
                <div key={row.id} className="case-answer-row">
                  {row.relief_recorded ? (
                    <span className="case-missing" aria-label="Recorded">
                      <CheckOutlined />
                    </span>
                  ) : (
                    <Checkbox
                      disabled={locked}
                      checked={reliefTicked.includes(row.id)}
                      onChange={(e) => setReliefTicked((t) => (e.target.checked ? [...t, row.id] : t.filter((id) => id !== row.id)))}
                      aria-label={`Tick relief paragraph ${row.label}`}
                    />
                  )}
                  <div className="case-answer-text">
                    <strong>{row.label}.</strong> {row.text}
                    {row.relief_recorded && <div className="case-missing">Recorded as a relief item</div>}
                  </div>
                </div>
              ))}
              {reliefTicked.length > 0 && (
                <Button size="small" className="case-after" loading={takeRelief.isPending} onClick={() => takeRelief.mutate(reliefTicked)}>
                  Record {reliefTicked.length} as relief items
                </Button>
              )}
            </>
          )}
          {data.relief.length === 0 ? (
            <div className="case-missing">No relief items to answer yet.</div>
          ) : (
            data.relief.map((r) => (
              <div key={r.id} className="case-answer-row">
                <span className="case-answer-id">{r.local_id}</span>
                <div className="case-answer-text">
                  {r.paragraph && <strong>{r.paragraph}. </strong>}
                  {r.wording}
                  {r.stance === "mixed" && <div className="case-missing">The responding parties answer this differently.</div>}
                  {r.merged_differ && <div className="case-missing">{MERGED_DIFFER}</div>}
                </div>
                <Radio.Group
                  aria-label={`Position on ${r.local_id}`}
                  disabled={locked}
                  value={r.stance && r.stance !== "mixed" ? r.stance : CLEAR}
                  onChange={(e) => relief.mutate({ id: r.id, stance: e.target.value === CLEAR ? "" : (e.target.value as ReliefStance) })}
                  options={[...RELIEF_STANCES, { value: CLEAR, label: "Not answered" }]}
                />
              </div>
            ))
          )}
          <p className="case-missing case-after">
            The legal basis, the responding parties' version of the facts and any defences are written in the draft; record
            defences or a counterclaim as our own claims.
          </p>
        </div>
      )}
    </Modal>
  );
}
