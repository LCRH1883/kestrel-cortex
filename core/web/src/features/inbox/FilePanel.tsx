import { Button } from "antd";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { CaseSuggestions } from "../chats/inbox/CaseSuggestions";
import { bytes, fileTag, kindLabel, shortDate } from "../evidence/kinds";
import { StatusDot } from "../evidence/StatusDot";
import { AssignForm } from "./AssignForm";
import { InboxDecisions, InboxKeys } from "./InboxDecisions";
import { STATUS_WORDS } from "./inboxQueues";
import { ReviewPanel } from "./ReviewPanel";
import { approvedCodes, inProceeding } from "./rowLinks";
import { JOB_STATUS, STATUS_CHIP, type InboxRow, type IntakeStatus } from "./types";
import type { useRetryJob } from "./useRetryJob";

interface FilePanelProps {
  row: InboxRow;
  pending?: IntakeStatus;
  onStatus: (s: IntakeStatus) => void;
  retry: ReturnType<typeof useRetryJob>;
}

/** The open file: where it belongs, its facts, and the private review. */
export function filePanelTabs(props: FilePanelProps): PanelTab[] {
  const { row } = props;
  return [
    { key: "decide", label: "Decide", children: <Decide key={row.id} {...props} /> },
    { key: "details", label: "Details", children: <Details {...props} /> },
    { key: "review", label: "Review", children: <ReviewPanel key={row.id} label={row.label} acquisitionId={row.id} />, destroyOnHidden: true },
  ];
}

function FileHead({ row }: { row: InboxRow }) {
  const code = approvedCodes(row)[0]?.code;
  return (
    <ItemHead
      label={code ? <RefLink className="id" to={inProceeding(code, row)} title={`Open this item in ${code}`}>{row.label}</RefLink>
        : <span className="mono">{row.label}</span>}
      tag={fileTag(row.original_filename, row.kind)}
      meta={`${bytes(row.size)} · added ${shortDate(row.created_at)}`}
      title={row.title}
      status={<StatusChip tone={STATUS_CHIP[row.status]}>{STATUS_WORDS[row.status]}</StatusChip>}
    />
  );
}

function Decide({ row, pending, onStatus }: FilePanelProps) {
  const codes = [...new Set(approvedCodes(row).map((g) => g.code))];
  return (
    <div className="inbox-panel">
      <FileHead row={row} />
      {row.kind === "chat" && codes.length === 0 && (
        <section className="inbox-panel-part">
          <h3>Suggested cases</h3>
          <CaseSuggestions acquisitionId={row.id} pending={["queued", "running"].includes(row.processing?.status ?? "")} />
        </section>
      )}
      <section className="inbox-panel-part">
        <h3>{codes.length ? "Also file in another case" : "Where does this belong?"}</h3>
        <AssignForm ids={[row.id]} assignedCodes={codes} />
        <InboxDecisions status={row.status} pending={pending} onDecide={onStatus} />
      </section>
      <InboxKeys />
    </div>
  );
}

function Details({ row, retry }: FilePanelProps) {
  const granted = approvedCodes(row);
  const job = row.processing;
  const state = JOB_STATUS.find((x) => x.value === job?.status);
  return (
    <div className="inbox-panel">
      <FileHead row={row} />
      <div className="inbox-panel-part">
        <PropertyList>
          <Prop label="File name">{row.original_filename}{row.version ? <span className="muted"> · v{row.version}</span> : null}</Prop>
          <Prop label="Kind">{kindLabel(row.kind)}{row.is_synthetic && <span className="muted"> · synthetic</span>}</Prop>
          <Prop label="Cases">
            {granted.length ? granted.map((g) => (
              <div key={`${g.code}-${g.purpose}-${g.audience}`}>
                <RefLink className="id" to={inProceeding(g.code, row)} title={`Open this item in ${g.code}`}>{g.code}</RefLink>{" "}
                <span className="muted">· {g.purpose} · {g.audience}</span>
              </div>
            )) : <span className="muted">Not in a case</span>}
          </Prop>
          <Prop label="Processing">
            <span className="inbox-cell-line">
              {job ? <StatusDot tone={state?.tone ?? "neutral"} title={job.error || undefined}>{state?.label ?? job.status_label}</StatusDot>
                : <span className="muted">None</span>}
              {job?.can_retry && <Button type="link" size="small" loading={retry.isPending} onClick={() => retry.mutate(job.id)}>Retry</Button>}
            </span>
            {job?.error && <div className="note inbox-warn">{job.failed_step ? `${job.failed_step}: ` : ""}{job.error}</div>}
          </Prop>
          <Prop label="Obtained">{row.method_label}</Prop>
          <Prop label="From">{row.received_from || null}</Prop>
          <Prop label="Received">{row.received_on ? shortDate(row.received_on) : null}</Prop>
          <Prop label="Added">{shortDate(row.created_at)}{row.batch && <span className="muted"> · {row.batch.label}</span>}</Prop>
          {row.duplicates.length > 0 && (
            <Prop label="Duplicates">Identical bytes also held as <span className="mono">{row.duplicates.map((d) => d.label).join(", ")}</span></Prop>
          )}
          {row.origin_proceeding && (
            <Prop label="Produced in">
              <RefLink className="id" to={`/c/${row.origin_proceeding}`} title="Open this proceeding">{row.origin_proceeding}</RefLink>
            </Prop>
          )}
          {row.conditions && <Prop label="Conditions"><span className="inbox-warn">{row.conditions}</span></Prop>}
        </PropertyList>
      </div>
    </div>
  );
}

/** Several ticked files: which ones, and filing them together. The other decisions are in the bar under the list. */
export function SelectedFiles({ rows, onDone }: { rows: InboxRow[]; onDone: () => void }) {
  return (
    <div className="inbox-panel">
      <ItemHead title={`${rows.length} files selected`} meta={rows.map((r) => r.label).join(", ")} />
      <section className="inbox-panel-part">
        <h3>Where do these belong?</h3>
        <AssignForm ids={rows.map((r) => r.id)} onDone={onDone} />
      </section>
      <InboxKeys />
    </div>
  );
}
