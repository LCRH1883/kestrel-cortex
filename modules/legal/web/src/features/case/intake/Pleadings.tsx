import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { refreshCase } from "../refresh";
import { Alert, App as AntApp, Button, Modal } from "antd";
import { useEffect, useState } from "react";
import { ApiError, type Proceeding } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl } from "@caseorg/ui/links/urls";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { AnswersModal } from "./AnswersModal";
import { intakeApi, pleadingsKey, type PleadingRow } from "./api";
import { SuggestionsModal } from "./SuggestionsModal";

const FILED_BY = { us: "Filed by us", other: "Filed by another party", "": "Who filed it is not stated" } as const;
const RESPONDING_ROLES = ["defendant", "defendant_cc", "respondent", "third_party"];

/** Overview: pleadings added to the case (ours already filed, or served on us), with suggestions and Start response. */
export function Pleadings({ proceeding: p }: { proceeding: Proceeding }) {
  const [suggesting, setSuggesting] = useState<PleadingRow | null>(null);
  const [starting, setStarting] = useState<PleadingRow | null>(null);
  const [answering, setAnswering] = useState<{ id: number; title: string } | null>(null);
  const rows = useQuery({ queryKey: pleadingsKey(p.code), queryFn: () => intakeApi.pleadings(p.code) });
  if (!rows.data?.length) return null;

  return (
    <>
      <h2 className="case-h">Pleadings in the case</h2>
      {rows.data.map((row) => {
        const open = row.responses.find((r) => !r.filed);
        const filed = row.responses.filter((r) => r.filed).length;
        return (
          <div key={row.id} className="case-pleading">
            <div className="case-pleading-text">
              <RefLink to={documentsUrl(p.code, row.id)} title="In case documents">{row.label}</RefLink>
              <span className="muted">
                {row.party ? `Filed by ${row.party.name}` : FILED_BY[row.filed_by]}
                {row.date && ` · ${row.date_kind.toLowerCase()} ${formatDate(row.date)}`}
                {row.paragraphs > 0 && ` · ${row.paragraphs} paragraphs`}
                {!row.has_file && " · no file yet"}
                {filed > 0 && " · response filed"}
              </span>
            </div>
            {row.has_file && <Button size="small" onClick={() => setSuggesting(row)}>Suggestions</Button>}
            {row.can_answer && open && (
              <Button size="small" onClick={() => setAnswering({ id: open.draft_id, title: row.label })}>Answer the claim</Button>
            )}
            {row.can_answer && !open && !filed && <Button size="small" onClick={() => setStarting(row)}>Start response</Button>}
          </div>
        );
      })}
      <SuggestionsModal proceeding={p} pleading={suggesting} onClose={() => setSuggesting(null)} />
      <StartResponseModal
        proceeding={p}
        pleading={starting}
        onClose={() => setStarting(null)}
        onStarted={(id, title) => {
          setStarting(null);
          setAnswering({ id, title });
        }}
      />
      <AnswersModal code={p.code} draftId={answering?.id ?? null} title={answering?.title ?? ""} onClose={() => setAnswering(null)} />
    </>
  );
}

function StartResponseModal({
  proceeding: p,
  pleading,
  onClose,
  onStarted,
}: {
  proceeding: Proceeding;
  pleading: PleadingRow | null;
  onClose: () => void;
  onStarted: (draftId: number, title: string) => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const ours = p.parties.filter((x) => x.side === "ours" && x.status !== "removed");
  const [chosen, setChosen] = useState<number[]>([]);
  useEffect(() => {
    if (pleading) setChosen(ours.filter((x) => RESPONDING_ROLES.includes(x.role)).map((x) => x.id));
    // Only when the dialog opens for a pleading.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pleading]);
  const start = useMutation({
    mutationFn: () => intakeApi.startResponse(p.code, pleading!.id, chosen),
    onSuccess: async (draft) => {
      await refreshCase(qc, p.code, "pleadings");
      message.success(`${draft.title} draft started.`);
      onStarted(draft.id, pleading!.label);
    },
    onError: (err) => message.error(err instanceof ApiError ? err.message : "Couldn't start the response."),
  });

  return (
    <Modal
      open={pleading !== null}
      title={`Start response · ${pleading?.label ?? ""}`}
      okText="Start response"
      okButtonProps={{ disabled: chosen.length === 0 }}
      confirmLoading={start.isPending}
      onOk={() => start.mutate()}
      onCancel={onClose}
      destroyOnHidden
    >
      <p className="muted">
        Makes a Word draft and a register entry (Draft) linked to this pleading. You then answer each paragraph and each
        item of relief; the draft is built from your answers.
      </p>
      {ours.length === 0 ? (
        <Alert
          type="info"
          showIcon
          title="No parties on our side yet."
          description="Add them from Suggestions, or under People & things → Parties & groups, then start the response."
        />
      ) : (
        <>
          <div className="case-label">The response is for:</div>
          <PartyIdsSelect
            label="The response is for"
            value={chosen}
            onChange={setChosen}
            parties={ours}
          />
        </>
      )}
    </Modal>
  );
}
