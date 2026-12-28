import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { correspondenceDownloadUrl } from "./api";
import type { Activity } from "./requestsApi";

/** The letter, email or version a record points at, each as a link. */
export function ActivitySource({ code, source }: { code: string; source: NonNullable<Activity["source"]> }) {
  const version = source.version_number && `Version ${source.version_number}`;
  return (
    <span className="letter-source">
      <RefLink to={correspondenceUrl(code, `letter-${source.entry_id}`)}>{source.subject}</RefLink>
      {source.email_label && <RefLink to={correspondenceUrl(code, source.email_label)}>{source.email_label}</RefLink>}
      {source.evidence_label && source.evidence_version
        ? <RefLink to={readerUrl(code, source.evidence_label, source.evidence_version)}>{version}</RefLink>
        : source.version_id && <a href={correspondenceDownloadUrl(code, source.entry_id, source.version_id)} download>{version}</a>}
    </span>
  );
}

/** What was recorded, on which letter, by whom and when. */
export function ActivityLine({ code, item, about }: { code: string; item: Activity; about?: string }) {
  return (
    <li>
      <span>{item.label}{about && <> · {about}</>}</span>
      {item.source && <ActivitySource code={code} source={item.source} />}
      <span className="letter-note num">{formatDateTime(item.created_at)} · {item.actor}</span>
    </li>
  );
}
