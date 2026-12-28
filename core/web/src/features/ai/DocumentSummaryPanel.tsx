import { api, ApiError } from "@caseorg/api-client/api";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Select } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import {
  defaultSummaryProfile,
  madeByWords,
  olderWords,
  summariseWords,
  summaryProfiles,
  type DocumentSummary,
  type DocumentSummaryState,
} from "./summaryWords";
import type { AiProfile } from "./types";
import { AiMark } from "./AiMark";
import { LeftOutNote } from "./LeftOutNote";
import "./documentSummary.css";

const summaryKey = (code: string, label: string) => ["ai-summary", code, label] as const;

/**
 * CF7: the document's AI-written summary in the reader's right panel, with "Summarise". Items marked not for
 * court are summarised by a local model only (the server refuses anything else). A new version shows the older
 * summary as out of date.
 */
export function DocumentSummaryPanel({ code, label, readOnly }: { code: string; label: string; readOnly?: boolean }) {
  const qc = useQueryClient();
  const url = `proceedings/${encodeURIComponent(code)}/ai/summaries/${encodeURIComponent(label)}`;
  const state = useQuery({ queryKey: summaryKey(code, label), queryFn: () => api<DocumentSummaryState>(url) });
  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<(AiProfile & { enabled?: boolean; is_default?: boolean })[]>("ai/profiles"),
    staleTime: 60_000,
  });
  const usable = summaryProfiles(profiles.data ?? [], !!state.data?.local_only);
  const [chosen, setChosen] = useState<number | null>(null);
  const profile = usable.find((p) => p.id === chosen) ?? defaultSummaryProfile(usable);
  const make = useMutation({
    mutationFn: () => api<DocumentSummaryState>(url, { method: "POST", body: JSON.stringify({ profile_id: profile?.id }) }),
    onSuccess: (data) => qc.setQueryData(summaryKey(code, label), data),
  });

  if (state.isPending) return null;
  if (state.isError) return null; // not available here: the rest of the reader says why
  const s = state.data;
  const shown: DocumentSummary | null = s.summary ?? s.older;
  return (
    <PanelSection title="Summary">
      <div className="dsum">
        {shown ? (
          <>
            <p className="dsum-mark">
              <AiMark>AI-written</AiMark>
              {s.summary ? null : <StatusChip tone="warn">Out of date</StatusChip>}
            </p>
            <p className={`dsum-text${s.summary ? "" : " is-old"}`}>{shown.text}</p>
            <p className="dsum-meta">
              {madeByWords(shown)} · version {shown.version} · {formatDateTime(shown.made_at)}
              {shown.partial ? " · only the first part was read" : ""}
            </p>
            <LeftOutNote code={code} places={shown.left_out} />
            {!s.summary && <p className="dsum-note">{olderWords(s)}</p>}
          </>
        ) : (
          <p className="dsum-note">No summary yet. A summary is written by AI and is not evidence.</p>
        )}
        {s.local_only && <p className="dsum-note">Marked not for court: only a local AI model can summarise it.</p>}
        {!readOnly && (
          profiles.isPending ? null : usable.length === 0 ? (
            <p className="dsum-note">
              {s.local_only ? "No local AI model is turned on. " : "No AI service is turned on. "}
              <Link to="/settings?section=ai-providers">Settings → AI models</Link>
            </p>
          ) : (
            <div className="dsum-row">
              {usable.length > 1 && (
                <Select size="small" aria-label="AI service for the summary" value={profile?.id}
                  onChange={(id: number) => setChosen(id)} popupMatchSelectWidth={false}
                  options={usable.map((p) => ({ value: p.id, label: p.name }))} />
              )}
              <Button size="small" loading={make.isPending} disabled={!profile} onClick={() => make.mutate()}>
                {summariseWords(s)}
              </Button>
            </div>
          )
        )}
        {make.isError && (
          <p className="dsum-error" role="alert">
            {make.error instanceof ApiError ? make.error.message : (make.error as Error).message}
          </p>
        )}
      </div>
    </PanelSection>
  );
}
