import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Select, Space } from "antd";
import { useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { pickerApi, sgKeys } from "./api";
import type { SuggestionDetail } from "./types";

export function FactChronologyActions({ code, s }: { code: string; s: SuggestionDetail }) {
  const qc = useQueryClient();
  const [mode, setMode] = useState<"event" | "date">();
  const [event, setEvent] = useState<string>();
  const [description, setDescription] = useState("");
  const base = `/c/${encodeURIComponent(code)}/analysis/suggestions`;
  const events = useQuery({
    queryKey: sgKeys.pickers(code, "events"),
    queryFn: () => pickerApi.events(code),
    enabled: mode === "date",
  });
  const propose = useMutation({
    mutationFn: (body: { event: number } | { description: string }) =>
      api<{ local_id: string }>(
        `proceedings/${encodeURIComponent(code)}/intelligence/facts/${encodeURIComponent(s.local_id)}/chronology`,
        { method: "POST", body: JSON.stringify({ revision: s.revision, ...body }) },
      ),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: sgKeys.all(code) }); },
  });
  const error = events.error || propose.error;

  return <PanelSection title="Review as chronology">
    <div className="an-pad">
      <Space direction="vertical" size="small" style={{ width: "100%" }}>
        <p className="an-note">Use only if the passage reports an occurrence. A separate proposal still needs review.</p>
        <Space wrap>
          <Button size="small" aria-pressed={mode === "event"} onClick={() => setMode("event")}>New event</Button>
          {!!s.fact?.fields.date && <Button size="small" aria-pressed={mode === "date"} onClick={() => setMode("date")}>
            Date for an existing event
          </Button>}
        </Space>
        {mode === "event" && <>
          <Input.TextArea aria-label="Verified event description" placeholder="Describe the reported occurrence in your own words"
            rows={2} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
          <Button size="small" disabled={!description.trim()} loading={propose.isPending}
            onClick={() => propose.mutate({ description: description.trim() })}>Propose event for review</Button>
        </>}
        {mode === "date" && <>
          <Select aria-label="Existing event for the date assertion" placeholder="Choose an event" value={event}
            onChange={setEvent} showSearch optionFilterProp="label" loading={events.isPending}
            options={events.data ?? []} style={{ width: "100%" }} />
          <Button size="small" disabled={!event} loading={propose.isPending} onClick={() => {
            if (event) propose.mutate({ event: Number(event) });
          }}>Propose date for review</Button>
        </>}
        {propose.data && <RefLink to={`${base}?status=all&sel=${encodeURIComponent(propose.data.local_id)}`}>
          Open {propose.data.local_id} for review
        </RefLink>}
        {error && <Alert type="error" title={error.message} />}
      </Space>
    </div>
  </PanelSection>;
}
