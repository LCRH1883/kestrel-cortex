import { api, ApiError } from "@caseorg/api-client/api";
import { LeftOutAll } from "@caseorg/core-web/features/ai/LeftOutAll";
import { readerUrl } from "@caseorg/ui/links/urls";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Popconfirm, Select, Space } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ROLE_OPTIONS, SIDE_OPTIONS } from "../parties/api";
import { refreshCase } from "../refresh";
import { intakeApi, type LocalPleadingProposal, type LocalPleadingSuggestions } from "./api";

const KIND_LABELS = {
  court: "Court",
  registry: "Registry",
  court_file_number: "Court file number",
  party: "Party",
  group: "Party group",
  lawyer: "Filing party’s lawyer",
  address: "Filing party’s address for service",
  email: "Filing party’s service email",
  claim: "Claim",
} as const;

interface Profile {
  id: number;
  name: string;
  destination: string;
  enabled: boolean;
  is_default: boolean;
}

const errorText = (error: unknown) => error instanceof ApiError ? error.message : "Something went wrong.";

export function LocalSuggestions({ code, familyId, versionId }: { code: string; familyId: number; versionId: number }) {
  const qc = useQueryClient();
  const profiles = useQuery({
    queryKey: ["ai-profiles"],
    queryFn: () => api<Profile[]>("ai/profiles"),
  });
  const local = (profiles.data ?? []).filter((p) => p.enabled && p.destination === "local_ai");
  const [chosen, setChosen] = useState<number | null>(null);
  const [consent, setConsent] = useState(false);
  const [review, setReview] = useState<LocalPleadingSuggestions | null>(null);
  const profile = local.find((p) => p.id === chosen) ?? local.find((p) => p.is_default) ?? local[0];

  const generate = useMutation({
    mutationFn: (id: number) => intakeApi.localSuggestions(code, familyId, versionId, id),
    onMutate: () => {
      setConsent(false);
      setReview(null);
    },
    onSuccess: setReview,
  });
  const confirm = useMutation({
    mutationFn: ({ token, side }: { token: string; side?: string }) =>
      intakeApi.confirmLocalSuggestion(code, familyId, token, side),
    onSuccess: async () => {
      await Promise.all([
        refreshCase(qc, code, "parties", "pleadings"),
        qc.invalidateQueries({ queryKey: ["case-roles", code] }),
        qc.invalidateQueries({ queryKey: ["pleading-suggestions", code, familyId] }),
      ]);
    },
  });

  return (
    <section aria-label="Local AI suggestions">
      <h3 className="case-h">Local AI suggestions</h3>
      {profiles.isError ? (
        <Alert type="error" showIcon title="Couldn’t load local AI models." />
      ) : profiles.isSuccess && !local.length ? (
        <p className="case-sub">Enable a local model in <Link to="/settings?section=ai-providers">AI model settings</Link>.</p>
      ) : profile ? (
        <Space orientation="vertical" size={8}>
          <Select
            aria-label="Local AI model for pleading suggestions"
            options={local.map((p) => ({ value: p.id, label: p.name }))}
            value={profile.id}
            onChange={(id) => { setChosen(id); setConsent(false); }}
            disabled={generate.isPending}
            popupMatchSelectWidth={false}
            className="case-side"
          />
          <Checkbox checked={consent} disabled={generate.isPending} onChange={(event) => setConsent(event.target.checked)}>
            Allow {profile.name} to read this pleading’s extracted text.
          </Checkbox>
          <Button
            disabled={!consent || confirm.isPending}
            loading={generate.isPending}
            onClick={() => generate.mutate(profile.id)}
          >
            Generate suggestions
          </Button>
        </Space>
      ) : null}
      {generate.isError && <Alert type="error" showIcon title={errorText(generate.error)} className="case-after" />}
      {review && (
        <>
          <p className="case-sub">
            Proposed by {review.profile} ({review.model}). Check the cited text before confirming each item.
            {review.partial && " The model read excerpts from the beginning and end."}
          </p>
          <LeftOutAll code={code} places={review.left_out} records={[]} some={review.some_left_out} />
          {!review.suggestions.length && <p className="case-sub">The model returned no source-backed suggestions.</p>}
          <div className="case-suggest-list">
            {review.suggestions.map((row) => (
              <ProposalRow
                key={row.token}
                row={row}
                sourceUrl={readerUrl(code, review.source.label, review.source.version, row.page, { reading: review.source.reading_id })}
                busy={confirm.isPending}
                onConfirm={(side) => confirm.mutateAsync({ token: row.token, side })}
              />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

function ProposalRow({ row, sourceUrl, busy, onConfirm }: {
  row: LocalPleadingProposal;
  sourceUrl: string;
  busy: boolean;
  onConfirm: (side?: string) => Promise<{ message: string }>;
}) {
  const [side, setSide] = useState(row.side);
  const [result, setResult] = useState("");
  const [error, setError] = useState("");
  const [skipped, setSkipped] = useState(false);
  const same = row.current?.toLowerCase() === row.value.toLowerCase();
  async function record() {
    setError("");
    try {
      const saved = await onConfirm(side);
      setResult(saved.message);
    } catch (err) {
      setError(errorText(err));
    }
  }
  if (skipped) return null;
  return (
    <div className="case-suggest-row">
      <div className="case-suggest-text">
        <strong>{KIND_LABELS[row.kind]}</strong>
        <div className="case-note">{row.value}</div>
        {row.role && <div className="case-sub">{ROLE_OPTIONS.find((role) => role.value === row.role)?.label}</div>}
        {row.members && <div className="case-sub">{row.members.join(", ")}</div>}
        {row.current && !same && <div className="case-sub">The case has {row.current}.</div>}
        <div className="case-sub case-note">
          <Link to={sourceUrl} target="_blank" rel="noopener noreferrer">Page {row.page}{row.paragraph ? ` ¶${row.paragraph.label}` : ""}</Link>
          {" · “"}{row.quote}{"”"}
        </div>
        {error && <Alert type="error" showIcon title={error} />}
      </div>
      <div className="case-suggest-action">
        {result || same ? (
          <span role="status">{result || "Already recorded"}</span>
        ) : (
          <Space wrap>
            {row.kind === "party" && <Select size="small" aria-label={`Side for ${row.value}`} value={side}
              onChange={setSide} options={SIDE_OPTIONS} className="case-side" disabled={busy} />}
            {row.current ? (
              <Popconfirm title={`Replace ${row.current} with ${row.value}?`} okText="Replace" onConfirm={record} disabled={busy}>
                <Button size="small" disabled={busy}>Replace</Button>
              </Popconfirm>
            ) : (
              <Button size="small" disabled={busy} onClick={() => void record()}>Confirm</Button>
            )}
            <Button size="small" type="text" disabled={busy} onClick={() => setSkipped(true)}>Skip</Button>
          </Space>
        )}
      </div>
    </div>
  );
}
