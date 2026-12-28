import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Select } from "antd";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import {
  CLAIM_ROLES, timelineUrl, type ClaimRole, type Timeline,
} from "@caseorg/core-web/features/chronology/types";
import { TextAction } from "./ui";

export function ProposeMembership({ code, claim, useId }: { code: string; claim: string; useId: number }) {
  const [open, setOpen] = useState(false);
  const [eventId, setEventId] = useState<number>();
  const [role, setRole] = useState<ClaimRole>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const url = timelineUrl(code);
  const timeline = useQuery({
    queryKey: ["chronology", code, url], queryFn: () => api<Timeline>(url), enabled: open,
  });
  const propose = useMutation({
    mutationFn: () => api<{ local_id: string }>(`proceedings/${code}/analysis/suggestions/rules`, {
      method: "POST", body: JSON.stringify({ claim, use_id: useId, event_id: eventId, role }),
    }),
    onSuccess: ({ local_id }) => {
      void qc.invalidateQueries({ queryKey: ["inbox-suggestions", code] });
      navigate(`/c/${code}/analysis/suggestions?status=all&sel=${local_id}`);
    },
  });
  if (!open) return <TextAction onClick={() => setOpen(true)}>Link existing event</TextAction>;
  const choices = timeline.data?.events
    .filter((e) => !e.claims.some((c) => c.case === code && c.claim === claim))
    .map((e) => ({ value: e.id, label: `${e.date_label} · ${e.description}` })) ?? [];
  return (
    <div className="cl-line" role="group" aria-label="Propose an existing event">
      <Select size="small" className="cl-pick-event" aria-label="Existing event" placeholder="Choose an event"
        showSearch optionFilterProp="label" value={eventId} onChange={setEventId}
        loading={timeline.isFetching} options={choices} notFoundContent="No matching unlinked events" />
      <Select size="small" className="cl-pick-role" aria-label="Event role" placeholder="Choose a role"
        value={role} onChange={setRole} options={CLAIM_ROLES} />
      <Button size="small" disabled={!role || !choices.some((c) => c.value === eventId)}
        loading={propose.isPending} onClick={() => propose.mutate()}>Propose link</Button>
      <TextAction onClick={() => setOpen(false)}>Cancel</TextAction>
      {(timeline.error || propose.error) && <Alert type="error" message={(timeline.error || propose.error)?.message} />}
    </div>
  );
}
