import { CheckCircleOutlined, ClockCircleOutlined, InfoCircleOutlined, PlusOutlined, UserOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import type { PartyOption } from "@caseorg/ui/parties/PartySelect";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate, zoneDate } from "@caseorg/ui/time/zoneTime";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Skeleton } from "antd";
import { useMemo, useState } from "react";
import { listCourtDates, updateCourtDate, type CourtDateItem } from "../calendar/api";
import { courtTimeInput, courtTimeText } from "../calendar/courtTime";
import { answersLine } from "./paragraphs/answers";
import { ReplyDateModal } from "./ReplyDateModal";
import { isOpen, NOT_CHECKED, repliesByDocument, replyWords, sourceWords, type DayWords, type ReplyWords } from "./replyDates";
import type { RegisterFamilyDetail, RegisterItem } from "./types";
import "./replyDate.css";

/** A court date's day in its own zone, "2027-01-06". */
export const replyDay = (row: CourtDateItem) => courtTimeInput(row.start_at, row.timezone).slice(0, 10);
const words = (): DayWords => ({
  day: replyDay, text: (r) => courtTimeText(r.start_at, r.timezone, r.all_day), today: zoneDate(new Date()),
});

/** The case's reply dates by document, from the court calendar's own list. */
export function useReplyDates(code: string) {
  const dates = useQuery({ queryKey: ["court-dates", code], queryFn: () => listCourtDates(code), enabled: !!code });
  const byDocument = useMemo(() => repliesByDocument(dates.data?.court_dates ?? [], replyDay), [dates.data]);
  return { byDocument, isPending: dates.isPending, isError: dates.isError, retry: () => void dates.refetch() };
}
export type ReplyDates = ReturnType<typeof useReplyDates>;

const ICON: Record<ReplyWords["state"], typeof ClockCircleOutlined> = {
  open: ClockCircleOutlined, passed: WarningOutlined, done: CheckCircleOutlined,
};

function Source({ code, row }: { code: string; row: CourtDateItem }) {
  const { text, label } = sourceWords(row);
  return (
    <span>
      {row.basis === "worked_out" && <><UserOutlined aria-hidden /> </>}
      {text}
      {label && <> <RefLink to={correspondenceUrl(code, label)} title="Open where this date came from"><span className="mono">{label}</span></RefLink></>}
    </span>
  );
}

/** The "Reply and answers" cell: the next reply date, then how much of a pleading is answered. */
export function ReplyCell({ code, item, replies }: { code: string; item: RegisterItem; replies: ReplyDates }) {
  const rows = replies.byDocument.get(item.id) ?? [];
  const answers = answersLine(item.answers);
  const row = rows[0];
  const said = row && replyWords(row, words());
  const Icon = said && ICON[said.state];
  return (
    <div className="cell2">
      {replies.isPending && <Skeleton.Input active size="small" />}
      {row && said && Icon && (
        <>
          <span className="cell2-plain"><Icon className={`reply-${said.state}`} aria-hidden /> {said.main}</span>
          <span className="cell2-sub">
            {said.who && <span>{said.who}</span>}
            {said.source && <Source code={code} row={row} />}
            {rows.length > 1 && <span>{rows.length - 1} more</span>}
          </span>
        </>
      )}
      {answers && (
        <span title="Answers recorded in this app">
          <span className="cell2-plain">{answers.text}</span>
          <span className="progress-thin reply-bar">
            <progress className="para-progress" value={answers.answered} max={answers.total} aria-label={answers.text} />
            {answers.toCheck > 0 && `${answers.toCheck} to check`}
          </span>
        </span>
      )}
    </div>
  );
}

/** The document's panel: each reply date, who replies and where the date comes from. */
export function ReplySection({ code, doc, parties, replies }: {
  code: string;
  doc: RegisterFamilyDetail;
  parties: PartyOption[];
  replies: ReplyDates;
}) {
  const [editing, setEditing] = useState<CourtDateItem | "new" | null>(null);
  const rows = replies.byDocument.get(doc.id) ?? [];
  const add = (
    <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} onClick={() => setEditing("new")}>Add a date</Button>
  );
  return (
    <PanelSection title="Reply" extra={!replies.isPending && !replies.isError && add}>
      {replies.isPending ? <Skeleton active paragraph={{ rows: 2 }} title={false} /> : replies.isError ? (
        <p>The court dates could not be read. <Button type="link" size="small" onClick={replies.retry}>Try again</Button></p>
      ) : rows.length === 0 ? <p className="muted">No reply date recorded</p> : (
        rows.map((row) => <OneReply key={row.id} code={code} row={row} onEdit={() => setEditing(row)} />)
      )}
      {editing && (
        <ReplyDateModal code={code} doc={doc} parties={parties} row={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      )}
    </PanelSection>
  );
}

const NOTE_LABEL: Record<string, string> = { worked_out: "Rule", court: "Order", document: "Where", agreed: "Where" };

function OneReply({ code, row, onEdit }: { code: string; row: CourtDateItem; onEdit: () => void }) {
  const queryClient = useQueryClient();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const say = words();
  const said = replyWords(row, say);
  const Icon = ICON[said.state];
  const title = said.state === "open" ? `Reply by ${say.text(row)}` : said.state === "done" ? "Replied" : said.main;
  const source = sourceWords(row);

  async function mark(status: string) {
    setBusy(true);
    try {
      await updateCourtDate(code, row.id, { status });
      await queryClient.invalidateQueries({ queryKey: ["court-dates", code] });
      void queryClient.invalidateQueries({ queryKey: ["calendar-preview", code] });
    } catch (e) {
      void message.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="reply-one" role="group" aria-label={title}>
      <div className="reply-head">
        <strong><Icon className={`reply-${said.state}`} aria-hidden /> {title}</strong>
        {row.basis === "worked_out" && <StatusChip tone="warn">Worked out</StatusChip>}
      </div>
      <PropertyList>
        {said.state === "done" && <Prop label="Was due">{say.text(row)}</Prop>}
        <Prop label="Who replies">{row.reply_party?.name ?? <span className="muted">Not recorded</span>}</Prop>
        <Prop label="Source">
          {source.text}{source.label && <> <RefLink to={correspondenceUrl(code, source.label)}><span className="mono">{source.label}</span></RefLink></>}
        </Prop>
        {row.basis_note && <Prop label={NOTE_LABEL[row.basis ?? ""] ?? "Note"}>{row.basis_note}</Prop>}
        {row.counted_from && (
          <Prop label="Counted from">{row.counted_event ? `${row.counted_event.label}, ` : ""}{formatDate(row.counted_from)}</Prop>
        )}
        <Prop label="Entered by">{row.created_by}{row.created_at && `, ${formatDate(zoneDate(row.created_at))}`}</Prop>
      </PropertyList>
      {row.counted_changed && isOpen(row) && (
        <p className="reply-changed" role="status"><WarningOutlined aria-hidden /> The starting date has changed. Check this date.</p>
      )}
      {isOpen(row) && <p className="reply-note"><InfoCircleOutlined aria-hidden /> {NOT_CHECKED}</p>}
      <div className="reply-do">
        {isOpen(row)
          ? <Button size="small" icon={<CheckCircleOutlined aria-hidden />} loading={busy} onClick={() => void mark("completed")}>Mark as replied</Button>
          : <Button size="small" loading={busy} onClick={() => void mark("scheduled")}>Not replied yet</Button>}
        <Button size="small" onClick={onEdit}>Edit</Button>
      </div>
    </div>
  );
}
