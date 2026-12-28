import { useQuery } from "@tanstack/react-query";
import { useMatch } from "react-router-dom";
import { api, type EvidenceDetail } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatsUrl, evidenceEmailUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { storedOnLine } from "../settings/storage";
import type { DetailQuery } from "./evidenceDetail";
import { EvidenceDetailsForm } from "./EvidenceDetailsForm";
import { ForCourt, TagsRow } from "./EvidenceForCourt";
import { DetailState, EvidenceHead, latestVersion } from "./EvidenceHead";
import { EvidenceVersions, SourcesAndPermissions } from "./EvidenceVersions";
import { RelatedEvidence } from "./RelatedEvidence";

function PrivateChatLink({ code, label }: { code: string; label: string }) {
  type Bookmark = { review: number; name: string; ranges: [number, number][] };
  const { data } = useQuery({
    queryKey: ["evidence", code, label, "chat-bookmarks"],
    queryFn: () => api<{ links: Bookmark[] }>(
      `proceedings/${code}/chats/bookmarks/${encodeURIComponent(label)}?all=1`),
  });
  return (data?.links ?? []).map((link) => (
    <div key={link.review}>
      <strong>{link.name}</strong>
      {link.ranges.map(([start, end]) => (
        <div key={start}>
          <RefLink to={`${chatsUrl(code)}?review=${link.review}&msg=${start}`}>
            Open private chat at message #{start}{end > start && `–${end}`}
          </RefLink>
        </div>
      ))}
    </div>
  ));
}

/** Where the item came from: a copy, an attachment, an earlier number, a file kept elsewhere. */
function Origins({ code, item: d }: { code: string; item: EvidenceDetail }) {
  const inEmail = useMatch("/c/:code/evidence-emails/*");
  const latest = latestVersion(d);
  const stored = storedOnLine(latest?.storage);
  const from = d.origin && <><span className="mono">{d.origin.case_code}</span> · <span className="mono">{d.origin.item_label}</span></>;
  return (
    <div className="ev-origins">
      <PrivateChatLink code={code} label={d.label} />
      {!inEmail && !d.area && latest?.kind === "email" && (
        <div><RefLink to={evidenceEmailUrl(code, d.label)}>Open in Email evidence</RefLink></div>
      )}
      {d.attachment_origins?.map((source) => (
        <div key={JSON.stringify(source)}>
          Version {source.child_version} came from part {source.locator ?? source.occurrence} of{" "}
          <RefLink to={readerUrl(code, source.parent, source.version, null)}>{source.parent} v{source.version}</RefLink>.
          Check the source and linked cases before using this attachment.
        </div>
      ))}
      {d.origin && (
        <div>
          Copied from {d.origin.case_exists ? <RefLink to={evidenceUrl(d.origin.case_code, d.origin.item_label)}>{from}</RefLink> : from}
          {d.origin.version ? ` v${d.origin.version}` : ""}
        </div>
      )}
      {d.copied_from && (
        <div>
          Copy of <RefLink to={evidenceUrl(code, d.copied_from.label)} className="mono">{d.copied_from.label}</RefLink>
          {d.copied_from.version ? ` v${d.copied_from.version}` : ""}
        </div>
      )}
      {!!d.duplicate_of?.length && <div>Recorded separately from <Labels code={code} labels={d.duplicate_of} />.</div>}
      {!!d.evidence_copies?.length && <div>Copies: <Labels code={code} labels={d.evidence_copies} /></div>}
      {!!d.old_labels?.length && <div>Earlier number: <span className="mono">{d.old_labels.join(", ")}</span></div>}
      {stored && <div role="status">{stored}</div>}
    </div>
  );
}

function Labels({ code, labels }: { code: string; labels: string[] }) {
  return labels.map((label, i) => (
    <span key={label}>{i > 0 && ", "}<RefLink to={evidenceUrl(code, label)} className="mono">{label}</RefLink></span>
  ));
}

/** What the item is: its head, details edited in place, what it is linked to, its versions and where it came from. */
export function EvidenceDetailsTab({ code, label, detail, onRemoved, onLink, openReview }: {
  code: string; label: string; detail: DetailQuery; onRemoved: (label: string) => void; onLink?: (label: string) => void;
  /** Opens the Review part, where tags and privilege are decided. */
  openReview?: () => void;
}) {
  const d = detail.data;
  if (!d || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  return (
    <>
      <EvidenceHead code={code} item={d}><Origins code={code} item={d} /></EvidenceHead>
      {!d.area && <>
        <EvidenceDetailsForm key={`form-${d.label}`} code={code} label={d.label}
          more={<TagsRow code={code} label={d.label} openReview={openReview} />} />
        <ForCourt key={`court-${d.label}`} code={code} item={d} openReview={openReview} />
        <RelatedEvidence key={d.label} code={code} item={d} onLink={onLink} />
      </>}
      <EvidenceVersions code={code} item={d} />
      <SourcesAndPermissions code={code} item={d} onRemoved={onRemoved} />
    </>
  );
}
