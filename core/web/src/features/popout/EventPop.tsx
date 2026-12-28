import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Skeleton } from "antd";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chronologyEventUrl, readerUrl } from "@caseorg/ui/links/urls";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { dateText } from "../chronology/eventDates";
import { EventDetail } from "../chronology/EventDetail";
import { AddAccountForm } from "../chronology/EventForms";
import { timelineUrl, type ChronEvent, type Timeline } from "../chronology/types";
import { PopProblem } from "./PopProblem";
import "./popContents.css";
import "./popPanels.css";

/** Related events are links to the chronology here: there is no list beside them to select in. */
const NONE = new Set<number>();

/** One chronology event in a window of its own, with its accounts and actions, read under this case's scope. */
export default function EventPop({ item: { code, id } }: { item: PopItem }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [adding, setAdding] = useState(false);
  const form = useRef<HTMLDivElement>(null);
  const known = /^\d+$/.test(id);
  // Under the chronology's key, so every change made to the chronology refreshes it.
  const event = useQuery({
    queryKey: ["chronology", code, "event", id],
    queryFn: () => api<ChronEvent>(`proceedings/${code}/events/${id}`),
    enabled: known,
    retry: false,
  });
  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  // Who can have given an account; the same request as the Chronology screen, made when the form opens.
  const timeline = useQuery({
    queryKey: ["chronology", code, timelineUrl(code)],
    queryFn: () => api<Timeline>(timelineUrl(code)),
    enabled: adding,
  });
  const share = useMutation({
    mutationFn: (to: string) => api(`proceedings/${code}/events/${id}/share`, { method: "POST", body: JSON.stringify({ to }) }),
    onSuccess: (_, to) => {
      void qc.invalidateQueries({ queryKey: ["chronology"] });
      message.success(`Event linked to ${to}. Its accounts appear there only where their sources are permitted.`);
    },
    onError: (e: Error) => message.error(e.message),
  });
  useEffect(() => { if (adding) form.current?.scrollIntoView({ block: "nearest" }); }, [adding]);

  const e = event.data;
  usePopTitle(e && {
    label: <RefLink to={chronologyEventUrl(code, e.id)}>{dateText(e.date_label)}</RefLink>,
    labelText: dateText(e.date_label),
    title: e.description,
  });
  if (!known) return <PopProblem missing="This window has no event to show." />;
  if (event.isPending) return <Skeleton active className="pop-pad" />;
  if (!e) return <PopProblem missing={`This event is not in ${code}.`} error={event.error} onRetry={() => void event.refetch()} />;
  return (
    <div className="ws-inspector pop-details">
      <EventDetail event={e} code={code} multiCase={false} known={NONE}
        others={(proceedings.data ?? []).filter((p) => p.code !== code)}
        onOpenSource={(src, inCase) => navigate(readerUrl(inCase, src.label, src.version, src.page_start ?? 1, { anchor: src.anchor_id }))}
        onAddAccount={() => setAdding(true)}
        onShare={(to) => share.mutate(to)}
        onSelect={(other) => navigate(chronologyEventUrl(code, other))} />
      {adding && (
        <div ref={form}>
          <PanelSection title="Add account">
            <div className="u5-pad">
              <AddAccountForm code={code} event={e} parties={timeline.data?.party_options ?? []}
                onDone={() => setAdding(false)} onCancel={() => setAdding(false)} />
            </div>
          </PanelSection>
        </div>
      )}
    </div>
  );
}
