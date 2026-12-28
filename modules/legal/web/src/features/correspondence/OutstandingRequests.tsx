import { Alert, Skeleton } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl } from "@caseorg/ui/links/urls";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { today, useOutstandingRequests } from "./requestsApi";
import { askedLine, requestGroups, requestState } from "./requestWords";

/** Every request in the case that still waits for an answer, the earliest deadline first. */
export function OutstandingRequests({ code, onOpen }: { code: string; onOpen: () => void }) {
  const query = useOutstandingRequests(code);
  if (query.isError) return <Alert type="error" showIcon title={query.error.message} />;
  if (query.isPending) return <Skeleton active />;
  if (!query.data.length) return <p className="letter-note">No outstanding requests.</p>;
  return (
    <>{requestGroups(query.data).map((group) => <section key={group.title} aria-label={group.title}>
    <h3 className="letter-group">{group.title} <span className="ps-count num">{group.rows.length}</span></h3>
    <ul className="letter-list">
      {group.rows.map((row) => {
        const state = requestState(row, today());
        return (
          <li key={row.id}>
            <div className="letter-line">
              <span className="letter-strong">{row.subject}</span>
              <StatusChip tone={state.tone}>{state.text}</StatusChip>
            </div>
            <span className="letter-note">
              {askedLine(row)} · {row.deadline ? `due ${formatDate(row.deadline)}` : "no deadline"}
            </span>
            <span><RefLink onClick={onOpen} to={correspondenceUrl(code, row.email_label || `letter-${row.origin_id}`)}>{row.origin_subject}</RefLink></span>
          </li>
        );
      })}
    </ul>
    </section>)}</>
  );
}
