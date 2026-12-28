import { AimOutlined, CalendarOutlined, CheckCircleOutlined, ClockCircleOutlined } from "@caseorg/ui/icons";
import { applicationsUrl, documentsUrl } from "@caseorg/ui/links/urls";
import { EMPTY_PARTY_SELECTION } from "@caseorg/ui/parties/PartySelections";
import { formatDate, zoneDate } from "@caseorg/ui/time/zoneTime";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { getCourtAhead, type CourtAheadItem } from "../calendar/api";
import { courtTimeText } from "../calendar/courtTime";
import { getCourtTimeline } from "./api";
import { filedPleadings, filedTitle } from "./courtEvents";
import type { ProceduralEventRow } from "./types";
import "./courtSteps.css";

/**
 * Where the case stands, across the top of the Court timeline: the last pleadings filed, today, the next deadline and
 * the next court date (hearings set on applications included), each in its own time zone. It is about the whole case,
 * so it reads its own events and never the page's filtered list.
 */
export function CourtSteps({ code, head, onSelect, onCalendar }: {
  code: string;
  /** On Home: the heading above the strip. With it, nothing shows until something is filed or ahead. */
  head?: ReactNode;
  onSelect: (event: ProceduralEventRow) => void;
  onCalendar: () => void;
}) {
  // The same key the page uses with no filter, so the usual visit reads the list once.
  const events = useQuery({
    queryKey: ["court-timeline", code, "", null, EMPTY_PARTY_SELECTION, "", "asc"],
    queryFn: () => getCourtTimeline(code, { homeClass: null, parties: EMPTY_PARTY_SELECTION, order: "asc" }),
    enabled: !!code,
  });
  // Under "court-dates", so a change in the calendar refreshes it. Applications change elsewhere: read it on each visit.
  const ahead = useQuery({
    queryKey: ["court-dates", code, "ahead"], queryFn: () => getCourtAhead(code), enabled: !!code, refetchOnMount: "always",
  });
  const today = zoneDate(new Date());
  const all = events.data?.items ?? [];
  const filed = filedPleadings(all, today).map((id) => all.find((e) => e.id === id)!);

  const next = (item: CourtAheadItem | null | undefined) => {
    if (ahead.isPending) return "Loading…";
    if (ahead.isError) {
      return <>The court dates could not be read. <Button type="link" size="small" onClick={() => void ahead.refetch()}>Try again</Button></>;
    }
    if (!item) return <>None ahead · <Button type="link" size="small" onClick={onCalendar}>Add one</Button></>;
    // A calendar deadline's kind only repeats the heading above it.
    const kind = item === ahead.data?.next_deadline && item.source === "court_date" ? "" : item.kind_label;
    const worked = item.basis === "worked_out";
    const words = [item.title || item.kind_label, item.title && kind, item.location].filter(Boolean).join(" · ");
    const to = item.source === "order_term" ? `${applicationsUrl(code, item.application_id ?? undefined)}?term=${item.id}`
      : item.application_id ? applicationsUrl(code, item.application_id)
      : item.reply_to ? documentsUrl(code, item.reply_to.id) : null;
    return (
      <>
        {courtTimeText(item.start_at, item.timezone, item.all_day)}
        {worked ? <span title="Worked out by a person"> · worked out</span> : TO_CONFIRM.has(item.status) && ` · ${item.status_label.toLowerCase()}`}
        <div className="court-step-what" title={item.reply_to ? `${words} · ${item.reply_to.label}` : words}>
          {to ? <Link to={to}>{words}</Link> : words}
        </div>
      </>
    );
  };

  const failed = events.isError || ahead.isError;
  if (head && !failed && (events.isPending || ahead.isPending
    || !(filed.length || ahead.data.next_court || ahead.data.next_deadline))) return null;

  const strip = (
    <ol className="court-steps" aria-label="Where the case stands">
      {events.isError && (
        <li className="court-step">
          <strong>Filed pleadings</strong>
          Could not be read. <Button type="link" size="small" onClick={() => void events.refetch()}>Try again</Button>
        </li>
      )}
      {filed.map((e) => {
        const title = filedTitle(e.title || e.event_kind_label);
        return (
          <li key={e.id} className="court-step">
            <div className="court-step-mark" title="Filed"><CheckCircleOutlined aria-label="Filed" /></div>
            <strong className="court-step-title" title={title}>{title}</strong>
            <Button type="link" size="small" aria-label={`${title}, filed ${formatDate(e.event_date)}: show this event`} onClick={() => onSelect(e)}>
              {formatDate(e.event_date)}
            </Button>
          </li>
        );
      })}
      <li className="court-step court-step--today" aria-current="date">
        <div className="court-step-mark"><AimOutlined aria-hidden /></div>
        <strong>You are here</strong>
        {formatDate(today)}
      </li>
      <li className="court-step court-step--ahead">
        <div className="court-step-mark"><ClockCircleOutlined aria-hidden /></div>
        <strong>Next deadline</strong>
        {next(ahead.data?.next_deadline)}
      </li>
      <li className="court-step court-step--ahead">
        <div className="court-step-mark"><CalendarOutlined aria-hidden /></div>
        <strong>Next court date</strong>
        {next(ahead.data?.next_court)}
      </li>
    </ol>
  );
  return head ? <section className="court-stands" aria-label="Where the court case stands">{head}{strip}</section> : strip;
}

/** Not firm yet: the word stands beside the date. */
const TO_CONFIRM = new Set(["tentative", "proposed", "reserved"]);
