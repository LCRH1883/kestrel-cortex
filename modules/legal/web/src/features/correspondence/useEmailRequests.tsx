import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { CorrespondenceExtension } from "@caseorg/core-web/features/correspondence/extension";
import type { MessageDetail } from "@caseorg/core-web/features/correspondence/types";
import { PlusOutlined } from "@caseorg/ui/icons";
import { AnsweredModal } from "./AnsweredModal";
import { HintBand } from "./HintBand";
import { RequestBand } from "./RequestBand";
import { RequestForm } from "./RequestForm";
import { RequestMarks } from "./RequestMarks";
import { changeRequest, requestFromEmail, today, useOutstandingRequests, useRequestHints, type RequestHint, type RequestValues } from "./requestsApi";
import { maybeMark, requestMarks, requestsByRow, whoAsks, type RequestRow } from "./requestWords";

const OPTIONS = [{ value: "you", label: "You asked, still open" }, { value: "them", label: "Asks you, still open" }];
const MAYBE = { value: "maybe", label: "May ask for something" };

/** Requests on the Correspondence screen: marks in the list, their filter, and the band and form of an open email. */
export function useEmailRequests(code: string) {
  const client = useQueryClient();
  const requests = useOutstandingRequests(code);
  const hints = useRequestHints(code);
  const [adding, setAdding] = useState<MessageDetail>();
  /** The hint the open form came from: "Yes, keep track". */
  const [from, setFrom] = useState<RequestHint>();
  const [changing, setChanging] = useState<RequestRow>();
  const [answering, setAnswering] = useState<RequestRow>();
  const byRow = useMemo(() => requestsByRow(requests.data ?? []), [requests.data]);
  // A message with a request of its own never has a hint, also while one of the two lists is older than the other.
  const maybe = useMemo(() => Object.keys(hints.data?.hints ?? {}).filter((label) => !byRow.has(label)), [hints.data, byRow]);
  const marks = useMemo(() => Object.fromEntries([
    ...[...byRow].map(([key, rows]) => [key, <RequestMarks key={key} marks={requestMarks(rows, today())} />]),
    ...maybe.map((key) => [key, <RequestMarks key={key} marks={[maybeMark]} />]),
  ]), [byRow, maybe]);
  const save = useMutation({
    mutationFn: (values: RequestValues) => changing
      ? changeRequest(code, changing.origin_id, changing.id, values) : requestFromEmail(code, adding!.label, values),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["correspondence-requests", code] });
      void client.invalidateQueries({ queryKey: ["case-correspondence", code] });
    },
  });

  const filter: CorrespondenceExtension["markFilter"] = {
    label: "Requests",
    options: hints.data?.on ? [...OPTIONS, MAYBE] : OPTIONS,
    find: (value) => {
      if (value === "maybe") return { messages: maybe, rows: [] };
      const keys = [...byRow].filter(([, rows]) => rows.some((r) => whoAsks(r) === value)).map(([key]) => key);
      return { messages: keys.filter((k) => !k.startsWith("letter-")), rows: keys.filter((k) => k.startsWith("letter-")) };
    },
  };
  const to = adding?.participants.find((p) => p.role === "to");
  return {
    count: requests.data?.length ?? 0,
    marks,
    filter,
    band: (m: MessageDetail) => (
      <>
        <RequestBand code={code} rows={byRow.get(m.label) ?? []} error={requests.error} onRetry={() => void requests.refetch()}
          onAnswer={setAnswering} onChange={setChanging} />
        {maybe.includes(m.label) && (
          <HintBand code={code} label={m.label} onKeep={(hint) => { setFrom(hint); setAdding(m); }} />
        )}
      </>
    ),
    actions: (m: MessageDetail) => [
      { key: "add-request", label: "Add a request…", icon: <PlusOutlined />, onSelect: () => { setFrom(undefined); setAdding(m); } },
    ],
    nodes: (
      <>
        <RequestForm open={!!adding || !!changing} title={changing ? "Change the request" : "Add a request"} request={changing}
          note={from && !from.copy ? "This message is protected, so its words were not copied here. Requests are also shown outside it." : undefined}
          start={adding && {
            subject: from?.copy ? from.quote.slice(0, 300) : "",
            asked_by: adding.direction === "outgoing" ? "you" : adding.direction === "incoming" ? "them" : undefined,
            responsible_party: to?.display_name || to?.address || "",
            asked_on: adding.sent_date ?? adding.sent_at_reported.slice(0, 10),
          }}
          pending={save.isPending} error={save.error} onSave={(values, done) => save.mutate(values, { onSuccess: done })}
          onClose={() => { save.reset(); setAdding(undefined); setFrom(undefined); setChanging(undefined); }} />
        <AnsweredModal code={code} row={answering} onClose={() => setAnswering(undefined)} />
      </>
    ),
  };
}
