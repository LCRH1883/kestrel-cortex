import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Skeleton } from "antd";
import { useState, type ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl, correspondenceUrl, evidenceUrl, readerUrl } from "@caseorg/ui/links/urls";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { PanelSection, StatusChip } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { getRegisterAsOf } from "./api";
import "./courtLists.css";
import { pleadingHistoryUrl } from "./historyText";
import type {
  DocumentFamilyBranch,
  ProceduralEventRow,
  ReconstructedActivityCategory,
  ReconstructedActivityItem,
  ReconstructedOperativeFamily,
  ReconstructedParagraph,
  RegisterAsOfResponse,
} from "./types";

const branches: { value: DocumentFamilyBranch; label: string }[] = [
  { value: "main", label: "Main" }, { value: "counterclaim", label: "Counterclaim" },
  { value: "third_party", label: "Third party" }, { value: "petition", label: "Petition" },
  { value: "application", label: "Application" }, { value: "appeal", label: "Appeal" },
  { value: "other", label: "Other" },
];

const activityCategories: { value: "all" | ReconstructedActivityCategory; label: string }[] = [
  { value: "all", label: "All" }, { value: "filing", label: "Filings" },
  { value: "event", label: "Events" }, { value: "correspondence", label: "Correspondence" },
  { value: "request", label: "Requests" },
];

interface Props {
  code: string;
  date: string;
  familyId: number | null;
  onDate: (date: string) => void;
}

export function HistoricalRegister({ code, date, familyId, onDate }: Props) {
  const [branch, setBranch] = useState<DocumentFamilyBranch>();
  const history = useQuery({
    queryKey: ["register-as-of", code, date, branch],
    queryFn: () => getRegisterAsOf(code, date, branch),
    enabled: !!code,
  });
  // The counts come from the unfiltered reading: a filtered one says 0 for every other branch.
  const all = useQuery({
    queryKey: ["register-as-of", code, date, undefined],
    queryFn: () => getRegisterAsOf(code, date, undefined),
    enabled: !!code,
  });
  const counts = new Map((all.data?.branch_summary ?? []).map((row) => [row.branch as string, row.operative_count]));
  return (
    <Workspace id="register-historical">
      <PageHeader title="Documents" sub={`As they stood on ${formatDate(date)} · read only`}
        actions={<Button onClick={() => onDate("")}>Return to current</Button>} />
      <PageTabs>
        <ViewTabs label="Court branch" active={branch ?? ""} controls="register-as-of"
          onSelect={(key) => setBranch((key || undefined) as DocumentFamilyBranch | undefined)}
          tabs={[{ key: "", label: "All branches", count: null },
            ...branches.map((b) => ({ key: b.value, label: b.label, count: counts.get(b.value) ?? null }))]} />
      </PageTabs>
      <div className="court-page">
        <div className="court-bar" role="group" aria-label="Historical filters">
          <DateFilter date={date} onDate={onDate} />
        </div>
        <div className="court-list reg-historical-results" id="register-as-of">
          {history.isPending ? <Skeleton active className="court-pad" /> : history.isError ? (
            <Alert className="court-pad" type="error" showIcon title="Could not reconstruct the register" description={history.error.message} />
          ) : <HistoricalResults data={history.data} familyId={familyId} />}
        </div>
      </div>
    </Workspace>
  );
}

export function DateFilter({ date, onDate }: Pick<Props, "date" | "onDate">) {
  return (
    <label className="reg-asof-wrap">
      <span>As of</span>
      <input type="date" className="reg-asof-input" aria-label="As of date" value={date}
        onChange={(event) => onDate(event.target.value)} />
    </label>
  );
}

function HistoricalResults({ data, familyId }: {
  data: RegisterAsOfResponse;
  familyId: Props["familyId"];
}) {
  const code = data.proceeding;
  return (
    <>
      <ActivityTimeline code={code} items={data.activity_timeline_as_of} />
      <PanelSection title="Operative court documents" count={data.families.length}>
        {data.families.length === 0 && <p className="muted">No operative court documents are dated by this day.</p>}
        {data.families.map((family) => <OperativeFamily key={family.id} code={code} family={family}
          selected={family.id === familyId} />)}
      </PanelSection>
      <HistoricalGroup title="Ended, undated or unreviewed court documents" count={data.undated_families.length}>
        <ul>{data.undated_families.map((family) => <li key={family.id}>{family.display_label} · {family.reason}</li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Later court documents" count={data.not_yet_existed_families.length}>
        <ul>{data.not_yet_existed_families.map((family) => <li key={family.id}>{family.display_label} · {family.reason}</li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Earlier-format pleadings" count={data.legacy_pleadings_as_of.length}>
        {data.legacy_pleadings_as_of.map((pleading) => (
          <details key={pleading.id}>
            <summary>{pleading.title} · {formatDate(pleading.filed_on)} · {pleading.branch_label}</summary>
            {pleading.paragraphs.map((row) => <p key={row.id}>{row.locator || row.label} {row.text}</p>)}
          </details>
        ))}
      </HistoricalGroup>
      <HistoricalGroup title="Undated earlier-format pleadings" count={data.undated_legacy_pleadings.length}>
        <ul>{data.undated_legacy_pleadings.map((row) => <li key={row.id}>{row.title} · {row.reason}</li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Claims linked to operative paragraphs" count={data.claims_as_of.length}>
        <ul>{data.claims_as_of.map((claim) => <li key={claim.id}>
          <RefLink to={claimUrl(code, claim.local_id)} title="Open the current claim record">{claim.local_id} · {claim.title}</RefLink>
          {" · "}{claim.operative_paragraphs.map((part) => `${part.family_label} ${part.locator || part.label}`).join("; ")}
          {claim.later_withdrawn && " · Later withdrawn"}{claim.later_struck && " · Later struck out"}{claim.later_orphaned && " · Later lost its paragraph link"}
        </li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Proceeding events" count={data.proceeding_events.length}>
        <Events code={code} rows={data.proceeding_events} />
      </HistoricalGroup>
      <HistoricalGroup title="Correspondence on record" count={data.correspondence_entries_as_of.length}>
        {data.correspondence_entries_as_of.map((row) => <details key={row.id}>
          <summary>{row.subject} · {formatDate(row.effective_date)} · {row.status_as_of_label}</summary>
          <p>{row.direction_label} · {row.channel_label} · {row.classification_label}</p>
          {row.source_email && <RefLink to={correspondenceUrl(code, row.source_email.label)}>{row.source_email.label}</RefLink>}
          {row.promoted_evidence && <RefLink to={evidenceUrl(code, row.promoted_evidence.label)}>{row.promoted_evidence.label}</RefLink>}
          {row.versions_as_of.length > 0 && <ul>{row.versions_as_of.map((version) => <li key={version.id}>
            Version {version.version_number} · {version.stage_label} · {formatDate(version.dated_on)}
            {version.evidence_label && version.evidence_version && <> · <RefLink
              to={readerUrl(code, version.evidence_label, version.evidence_version)}>{version.evidence_label}</RefLink></>}
          </li>)}</ul>}
        </details>)}
      </HistoricalGroup>
      <HistoricalGroup title="Undated correspondence" count={data.undated_correspondence_entries.length}>
        <ul>{data.undated_correspondence_entries.map((row) => <li key={row.id}>{row.subject} · {row.reason}</li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Imported email correspondence" count={data.correspondence_emails_as_of.length}>
        {data.correspondence_emails_as_of.map((email) => <details key={email.id}>
          <summary>
            {email.subject || email.evidence_label} · {formatDate(email.effective_date)}
            {email.direction_label && ` · ${email.direction_label}`}
            {email.attachment_count > 0 && ` · ${email.attachment_count} attachment${email.attachment_count === 1 ? "" : "s"}`}
          </summary>
          <p>
            <RefLink to={correspondenceUrl(code, email.evidence_label)}>{email.evidence_label}</RefLink>
            {email.sender && ` · From ${email.sender}`}
            {email.recipients.length > 0 && ` · To ${email.recipients.join(", ")}`}
          </p>
          {email.attachments.length > 0 && <ul>{email.attachments.map((att, idx) => <li key={`${att.evidence_label}-${idx}`}>
            <RefLink to={evidenceUrl(code, att.evidence_label)}>{att.filename || att.evidence_label}</RefLink>
          </li>)}</ul>}
        </details>)}
      </HistoricalGroup>
      <HistoricalGroup title="Undated imported emails" count={data.undated_correspondence_emails.length}>
        <ul>{data.undated_correspondence_emails.map((email) => <li key={email.id}>
          <RefLink to={correspondenceUrl(code, email.evidence_label)}>{email.evidence_label}</RefLink>
          {" · "}{email.subject || email.evidence_label} · {email.reason}
        </li>)}</ul>
      </HistoricalGroup>
      <HistoricalGroup title="Correspondence requests" count={data.correspondence_requests_as_of.length}>
        {data.correspondence_requests_as_of.map((row) => <details key={row.id}>
          <summary>{row.subject} · {row.status_as_of_label}</summary>
          <p>{row.responsible_party}{row.asked_on && ` · Asked ${formatDate(row.asked_on)}`}{row.deadline && ` · Due ${formatDate(row.deadline)}`}</p>
          {row.origin_source_email && <RefLink to={correspondenceUrl(code, row.origin_source_email.label)}>{row.origin_subject}</RefLink>}
          {row.activities_as_of.length > 0 && <ul>{row.activities_as_of.map((activity) => <li key={activity.id}>
            {formatDate(activity.recorded_date)} · {activity.kind_label}
            {activity.source?.email_label ? <> · <RefLink to={correspondenceUrl(code, activity.source.email_label)}>
              {activity.source.subject}
            </RefLink></> : activity.source?.evidence_label && activity.source.evidence_version ? <> · <RefLink
              to={readerUrl(code, activity.source.evidence_label, activity.source.evidence_version)}>
              {activity.source.subject}
            </RefLink></> : null}
          </li>)}</ul>}
        </details>)}
      </HistoricalGroup>
    </>
  );
}

function ActivityTimeline({ code, items }: { code: string; items: ReconstructedActivityItem[] }) {
  const [category, setCategory] = useState<"all" | ReconstructedActivityCategory>("all");
  const filtered = category === "all" ? items : items.filter((item) => item.category === category);
  return (
    <PanelSection title="Filing & correspondence activity" count={filtered.length} extra={
      <PickMenu label="Activity category filter" hideLabel value={category} onChange={setCategory}
        options={activityCategories.map((opt) => ({
          value: opt.value,
          label: `${opt.label} (${opt.value === "all" ? items.length : items.filter((i) => i.category === opt.value).length})`,
        }))} />
    }>
      {filtered.length === 0 ? <p className="muted">No dated activity recorded by this day.</p> : (
        <ul aria-label="Filing and correspondence activity">
          {filtered.map((item) => <ActivityRow key={item.activity_id} code={code} item={item} />)}
        </ul>
      )}
    </PanelSection>
  );
}

function ActivityRow({ code, item }: { code: string; item: ReconstructedActivityItem }) {
  return (
    <li>
      <span className="num">{formatDate(item.date)}</span>
      {" · "}<span className="chip chip--tag">{item.kind_label}</span>
      {" "}{item.title}
      {item.version_number != null && item.category === "filing" && ` (v${item.version_number})`}
      {item.category === "filing" && item.family_id != null && (
        <>{" "}<StatusChip tone={item.is_operative_as_of ? "ok" : "warn"}>{item.is_operative_as_of ? "Operative" : "Superseded"}</StatusChip></>
      )}
      {item.actor_label && ` · ${item.actor_label}`}
      {item.sender && ` · From ${item.sender}`}
      {item.responsible_party && ` · ${item.responsible_party}`}
      {item.evidence?.label && item.evidence.version && <> · <RefLink
        to={readerUrl(code, item.evidence.label, item.evidence.version)}>{item.evidence.label}</RefLink></>}
      {item.proof && <> · <RefLink to={readerUrl(code, item.proof.label, item.proof.version)}>{item.proof.label}</RefLink></>}
      {item.evidence_label && <> · <RefLink to={correspondenceUrl(code, item.evidence_label)}>{item.evidence_label}</RefLink></>}
      {item.source_email && <> · <RefLink to={correspondenceUrl(code, item.source_email.label)}>{item.source_email.label}</RefLink></>}
      {item.source_correspondence && <> · <RefLink
        to={correspondenceUrl(code, item.source_correspondence.label)}>{item.source_correspondence.label}</RefLink></>}
      {item.promoted_evidence && <> · <RefLink
        to={evidenceUrl(code, item.promoted_evidence.label)}>{item.promoted_evidence.label}</RefLink></>}
      {item.source?.email_label ? <> · <RefLink
        to={correspondenceUrl(code, item.source.email_label)}>{item.source.subject}</RefLink></>
        : item.source?.evidence_label && item.source.evidence_version ? <> · <RefLink
          to={readerUrl(code, item.source.evidence_label, item.source.evidence_version)}>{item.source.subject}</RefLink></> : null}
      {item.version_files && item.version_files.length > 0 && <> · Files: {item.version_files.map((vf) => (
        <RefLink key={vf.id} className="reg-historical-ref" to={evidenceUrl(code, vf.evidence_label)}>
          {vf.evidence_label} ({vf.kind_label})
        </RefLink>
      ))}</>}
      {item.attachments && item.attachments.length > 0 && <> · Attachments: {item.attachments.map((att, idx) => (
        <RefLink key={`${att.evidence_label}-${idx}`} className="reg-historical-ref" to={evidenceUrl(code, att.evidence_label)}>
          {att.filename || att.evidence_label}
        </RefLink>
      ))}</>}
    </li>
  );
}

function HistoricalGroup({ title, count, children }: { title: string; count: number; children: ReactNode }) {
  return count > 0 && <PanelSection title={title} count={count}>{children}</PanelSection>;
}

function OperativeFamily({ code, family, selected }: { code: string; family: ReconstructedOperativeFamily; selected: boolean }) {
  const version = family.operative_version;
  const source = version.evidence;
  return (
    <details open={selected || undefined}>
      <summary>{version.title || family.display_label} · v{version.version_number} · {formatDate(family.operative_version_date)} · {family.branch_label}</summary>
      {source?.label && source.version && <p><RefLink to={readerUrl(code, source.label, source.version)}>{source.label} v{source.version}</RefLink></p>}
      {family.doc_type.is_pleading && family.paragraphs.length > 0 && <p>
        <RefLink to={pleadingHistoryUrl(code, family.id, { version: version.id })}>What changed since this version</RefLink>
      </p>}
      {version.version_files.length > 0 && <ul>{version.version_files.map((file) => <li key={file.id}>{file.kind_label} ·
        {" "}<RefLink to={evidenceUrl(code, file.evidence_label)}>{file.evidence_label}</RefLink>
      </li>)}</ul>}
      {family.related_children_as_of.length > 0 && <p>Related documents · {family.related_children_as_of.map((child) =>
        `${child.display_label} v${child.operative_version_number}`).join(", ")}</p>}
      <Events code={code} rows={family.events} />
      {family.paragraphs.map((paragraph) => <HistoricalParagraph key={paragraph.id} code={code} paragraph={paragraph}
        source={source} />)}
      {family.supplements_as_of.map((added) => <section key={added.id} aria-label={`Supplement v${added.version_number}`}>
        <p><strong>Read together with v{added.version_number} · {added.title || added.role_label} · {formatDate(added.version_date)}</strong></p>
        {added.paragraphs.map((paragraph) => <HistoricalParagraph key={paragraph.id} code={code} paragraph={paragraph}
          source={added.evidence} />)}
      </section>)}
    </details>
  );
}

function HistoricalParagraph({ code, paragraph, source }: {
  code: string;
  paragraph: ReconstructedParagraph;
  source: ReconstructedOperativeFamily["operative_version"]["evidence"];
}) {
  const label = paragraph.locator || paragraph.label;
  return (
    <div className="reg-historical-paragraph">
      <p>
        {source?.label && source.version && label ? <RefLink to={readerUrl(code, source.label, source.version, paragraph.page,
          { anchor: paragraph.anchor_id })}>{label}</RefLink> : <strong>{label}</strong>}
        {" "}{paragraph.text}
      </p>
      {paragraph.claims.length > 0 && <p>Claims · {paragraph.claims.map((claim) => (
        <RefLink className="reg-historical-ref" key={claim.link_id} to={claimUrl(code, claim.local_id)}
          title="Open the current claim record">{claim.local_id}</RefLink>
      ))}</p>}
      {([
        ["Responses as of this date", paragraph.as_of_responses],
        ["Later responses", paragraph.post_dated_responses],
        ["Undated responses", paragraph.undated_responses],
      ] as const).map(([title, responses]) => responses.length > 0 && <details key={title}>
        <summary>{title} ({responses.length})</summary>
        <ul>{responses.map((response) => <li key={response.id}>{response.responding_party} · {response.stance_label}
          {response.responding_locator && ` · ${response.responding_locator}`}
          {response.summary && ` · ${response.summary}`}
        </li>)}</ul>
      </details>)}
      {paragraph.origin_mappings.length + paragraph.subsequent_mappings.length > 0 && <details>
        <summary>Paragraph lineage</summary>
        <ul>{[...paragraph.origin_mappings, ...paragraph.subsequent_mappings].map((mapping) => <li key={mapping.mapping_id}>
          v{mapping.from_version_number} {mapping.old_paragraph_label} → v{mapping.to_version_number} {mapping.new_paragraph_label}
          {" · "}{mapping.kind_label}{mapping.to_version_date && ` · ${formatDate(mapping.to_version_date)}`}
        </li>)}</ul>
      </details>}
    </div>
  );
}

function Events({ code, rows }: { code: string; rows: ProceduralEventRow[] }) {
  return rows.length > 0 && <ul aria-label="Procedural events">{rows.map((event) => <li key={event.id}>
    {formatDate(event.event_date)} · {event.event_kind_label}{event.title && ` · ${event.title}`}
    {event.actor_label && ` · ${event.actor_label}`}
    {event.proof && <> · <RefLink to={readerUrl(code, event.proof.label, event.proof.version)}>{event.proof.label}</RefLink></>}
  </li>)}</ul>;
}
