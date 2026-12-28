import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { Failure } from "./controls";
import { submit } from "./data";
import { fileSize } from "./evidenceData";
import { languageLabel, modelLabel, type ModelList, type Reading, type TranscriptAction } from "./transcriptData";

const modelKey = ["speech-models"] as const;
const path = "speech-models";

interface Props {
  current?: Reading;
  readings: Reading[];
  busy: boolean;
  act: (action: TranscriptAction) => void;
  open: (id: number) => void;
}

export function SpeechSetup({ current, readings, busy, act, open }: Props) {
  const cache = useQueryClient();
  const [model, setModel] = useState(current?.model);
  const [language, setLanguage] = useState(current?.language || "");
  const models = useQuery({
    queryKey: modelKey, queryFn: ({ signal }) => api<ModelList>(path, { signal }),
    refetchInterval: query => query.state.data?.models.some(m => m.state === "downloading") ? 1000 : false,
  });
  const install = useMutation({
    mutationFn: (request: { action: "download" | "pause"; model: string }) => submit<ModelList>(path, "POST", request),
    onSuccess: data => cache.setQueryData(modelKey, data),
  });
  if (models.isError) return <Failure error={models.error} retry={() => void models.refetch()} />;
  if (!models.data) return <p role="status">Checking speech models…</p>;
  const list = models.data.models;
  const chosen = list.find(m => m.name === model) ?? list.find(m => m.state !== "absent") ?? list[0];
  const name = chosen.name;
  const previous = readings.find(r => r.model === name && r.language === language && r.revision === chosen.revision);
  const running = chosen.state === "downloading";
  const size = fileSize(chosen.size);
  const button = previous?.state === "failed" ? "Try again" : previous ? "Continue transcription" : "Transcribe recording";
  return <div className="speech-setup">
    <p className="muted">Speech recognition runs on this computer. Your recording stays here.</p>
    <div className="compact-actions speech-fields">
      <label>Speech model<select value={name} onChange={event => setModel(event.target.value)}>
        {list.map(m => <option key={m.name} value={m.name}>{modelLabel(m.name)} · {m.name === "base" ? "Faster" : "More accurate"}
          {m.state === "ready" ? " · Installed" : " · " + fileSize(m.size)}</option>)}
      </select></label>
      <label>Spoken language<select value={language} onChange={event => setLanguage(event.target.value)}>
        <option value="">{languageLabel("")}</option>
        {models.data.languages.map(code => <option key={code} value={code}>{languageLabel(code)}</option>)}
      </select></label>
      {previous?.state === "done"
        ? <button type="button" className="secondary" onClick={() => open(previous.id)}>Open saved transcript</button>
        : chosen.state === "ready"
          ? <button type="button" className="primary" disabled={busy} onClick={() => act({ action: "start", model: name, language })}>
            {busy ? "Starting…" : button}</button>
          : <button type="button" className="secondary" disabled={install.isPending} onClick={() =>
            install.mutate({ model: name, action: running ? "pause" : "download" })}>
            {running ? "Pause download" : chosen.received > 0 ? "Resume download" : "Download " + modelLabel(name)}</button>}
    </div>
    {previous?.state === "done" ? <p className="muted">This version is saved. Choose a different language or model to make another.</p>
      : running ? <div role="status">
        <progress className="recognition-progress" value={chosen.received} max={chosen.size} aria-label="Model download" />
        Downloading {modelLabel(name)} · {fileSize(chosen.received)} of {size}
      </div> : chosen.state === "absent" && <p className="muted">Download this model once from Hugging Face ({size}). You can then transcribe offline.</p>}
    {chosen.error && <p role="alert">{chosen.error}</p>}
    {install.isError && <Failure error={install.error} />}
  </div>;
}
