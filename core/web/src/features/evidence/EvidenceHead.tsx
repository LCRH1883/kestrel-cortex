import { BookOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, type EvidenceDetail, type VersionSummary } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { RecordLinks } from "../links/RecordLinks";
import { useEvidenceCoding } from "./EvidenceCoding";
import type { DetailQuery } from "./evidenceDetail";
import { FlagChips } from "./FlagBadges";
import { canRead, canReadAsTranscript, fileTag, readerLink } from "./kinds";

/** The newest version of an item: the one its head, preview and buttons are about. */
export function latestVersion(item: EvidenceDetail): VersionSummary | undefined {
  return item.versions.reduce<VersionSummary | undefined>((a, b) => (a && a.number > b.number ? a : b), undefined);
}

/** Loading or an error, where an item's part would be. */
export function DetailState({ code, label, detail }: { code: string; label: string; detail: DetailQuery }) {
  if (detail.isPending) return <div className="pad"><Skeleton active /></div>;
  if (!detail.isError) return null;
  return (
    <div className="pad">
      <Alert type="error" showIcon action={<Button size="small" onClick={() => detail.refetch()}>Retry</Button>}
        title={detail.error instanceof ApiError && detail.error.status === 404
          ? `${label} is not available in ${code}` : detail.error.message} />
    </div>
  );
}

/** The links button stays beside the title's last word instead of falling onto a line of its own. */
function TitleWithLinks({ title, links }: { title: string; links: ReactNode }) {
  const at = title.lastIndexOf(" ") + 1;
  return <>{title.slice(0, at)}<span className="ev-title-end">{title.slice(at)} {links}</span></>;
}

/** The same top on every part of one item: label, format and pages, title, states, and Open in reader. */
export function EvidenceHead({ code, item, note, used, children }: {
  code: string; item: EvidenceDetail; note?: ReactNode;
  /** "used in 7 places", on the Uses part. */
  used?: string;
  /** Lines about where the item came from. */
  children?: ReactNode;
}) {
  const navigate = useNavigate();
  const latest = latestVersion(item);
  const pages = latest?.extraction?.page_count;
  const coding = useEvidenceCoding(code);
  const unread = !item.area && !item.placeholder && coding.isSuccess &&
    (coding.data.items[item.label]?.relevance ?? "unreviewed") === "unreviewed";
  const read = latest && canRead(latest);
  const transcript = latest && !item.area && canReadAsTranscript(latest);
  return (
    <ItemHead
      label={<RefLink className="id" to={evidenceUrl(code, item.label)}>{item.label}</RefLink>}
      tag={latest ? fileTag(latest.original_name, latest.kind) : undefined}
      meta={[pages && `${pages} ${pages === 1 ? "page" : "pages"}`, used].filter(Boolean).join(" · ") || undefined}
      title={item.area ? item.title : <TitleWithLinks title={item.title} links={<RecordLinks code={code} source={`evidence:${item.label}`} />} />}
      status={unread || item.placeholder || item.flags?.length ? <>
        {item.placeholder && <StatusChip>Physical item, no file</StatusChip>}
        {unread && <StatusChip>Not reviewed</StatusChip>}
        <FlagChips flags={item.flags} />
      </> : undefined}
      actions={read || transcript ? <>
        {read && <Button type="primary" icon={<BookOutlined aria-hidden />} onClick={() => navigate(readerLink(code, item.label, latest))}>
          {latest.kind === "chat" ? "Open in Chats" : "Open in reader"}
        </Button>}
        {transcript && <Button onClick={() => navigate(`/c/${encodeURIComponent(code)}/transcripts?check=${encodeURIComponent(item.label)}`)}>
          Read as transcript
        </Button>}
      </> : undefined}
    >
      {note && <p className="note">{note}</p>}
      {children}
    </ItemHead>
  );
}
