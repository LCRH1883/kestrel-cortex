import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Radio, Select, Skeleton } from "antd";
import { useDeferredValue, useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { personText, type ConversationView, type MessagePage } from "@caseorg/core-web/features/correspondence/types";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { listCaseCorrespondence } from "./api";
import { answerOptions, answerValues } from "./answerWords";
import { recordActivity } from "./requestsApi";
import type { RequestRow } from "./requestWords";

/** How a request in an email was answered. Nothing is picked beforehand: the person says which message it was. */
export function AnsweredModal({ code, row, onClose }: { code: string; row?: RequestRow; onClose: () => void }) {
  const client = useQueryClient();
  const [choice, setChoice] = useState<string>();
  const [other, setOther] = useState<string>();
  const [typed, setTyped] = useState("");
  const q = useDeferredValue(typed.trim());
  useEffect(() => { setChoice(undefined); setOther(undefined); setTyped(""); }, [row?.id]);
  const label = row?.email_label ?? "";
  const thread = useQuery({
    queryKey: ["correspondence", code, label, "conversation"],
    queryFn: () => api<ConversationView>(`proceedings/${code}/correspondence/${label}/conversation`),
    enabled: !!label,
  });
  const found = useQuery({
    queryKey: ["correspondence", code, "answers", q],
    queryFn: ({ signal }) => api<MessagePage>(`proceedings/${code}/correspondence?${new URLSearchParams({ q, sort: "-sent", limit: "50" })}`, { signal }),
    enabled: !!row && choice === "other",
  });
  const letters = useQuery({ queryKey: ["case-correspondence", code], queryFn: () => listCaseCorrespondence(code), enabled: !!row && choice === "other" });
  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => recordActivity(code, row!.origin_id, { request_id: row!.id, ...values }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["correspondence-requests", code] });
      void client.invalidateQueries({ queryKey: ["case-correspondence", code] });
      onClose();
    },
  });
  useEffect(() => save.reset(), [row?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const later = thread.data ? answerOptions(thread.data.messages, label) : [];
  const written = (letters.data?.items ?? []).filter((e) => !e.source_email && e.id !== row?.origin_id
    && (!q || e.subject.toLocaleLowerCase().includes(q.toLocaleLowerCase())));
  const values = answerValues(choice, other, letters.data?.items ?? []);
  return (
    <Modal title="How was it answered?" open={!!row} onCancel={onClose} okText="Save" confirmLoading={save.isPending}
      okButtonProps={{ disabled: !values }} onOk={() => values && save.mutate(values)} destroyOnHidden>
      {save.error && <Alert type="error" showIcon title={save.error.message} />}
      {row && <p className="letter-note">{row.subject}</p>}
      {thread.isError && <Alert type="warning" showIcon title="The thread could not be loaded. You can still choose another message." />}
      {thread.isPending && !!label ? <Skeleton active /> : (
        <Radio.Group className="request-answers" value={choice} onChange={(e) => setChoice(e.target.value)} aria-label="How was it answered?">
          {later.map((m) => (
            <Radio key={m.label} value={`email:${m.label}`}>
              {m.from.map(personText).join(", ") || "(no sender)"}, {formatDate(m.sent_at_reported.slice(0, 10)) || "no date"} · {m.label}
              <div className="letter-note">{m.subject || "(no subject)"}</div>
            </Radio>
          ))}
          <Radio value="other">In another message or letter</Radio>
          {choice === "other" && (
            <Select showSearch filterOption={false} searchValue={typed} onSearch={setTyped} value={other} onChange={setOther}
              aria-label="Message or letter" placeholder="Search by subject, person, number or text" loading={found.isFetching}
              notFoundContent={found.isError ? "Could not search" : found.isFetching ? "Searching…" : "Nothing found"}
              options={[
                { label: "Messages", options: (found.data?.results ?? []).filter((m) => m.label !== label).map((m) => ({
                  value: `email:${m.label}`,
                  label: [m.subject || "(no subject)", m.from.map(personText).join(", "), formatDate(m.sent_at_reported.slice(0, 10)), m.label].filter(Boolean).join(" · "),
                })) },
                { label: "Letters written here", options: written.map((e) => ({
                  value: `letter:${e.id}`, label: [e.subject, formatDate(e.correspondence_date)].filter(Boolean).join(" · "),
                })) },
              ].filter((g) => g.options.length)} />
          )}
          <Radio value="none">It was answered another way</Radio>
        </Radio.Group>
      )}
    </Modal>
  );
}
