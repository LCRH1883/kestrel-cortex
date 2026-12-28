import { displayDate } from "./data";
import { isClosed, type WorkItem } from "./workData";
import "./WorkPage.css";

function localDate(day: string) {
  return displayDate(day + "T12:00:00");
}

export function WorkSchedule({ row, today }: { row: WorkItem; today: string }) {
  if (!row.due_on && !row.follow_up_on) return null;
  const active = !isClosed(row.status);
  const due = row.due_on, follow = row.follow_up_on;
  return <span className="work-schedule">
    {due && <time dateTime={due} className={active && due < today ? "work-overdue" : undefined}>
      {active && due < today ? "Overdue" : active && due === today ? "Due today" : "Due"} · {localDate(due)}
    </time>}
    {follow && <time dateTime={follow} className={active && follow <= today ? "work-follow" : undefined}>
      {active && follow <= today ? "Follow-up due" : "Follow-up"} · {localDate(follow)}
    </time>}
  </span>;
}
