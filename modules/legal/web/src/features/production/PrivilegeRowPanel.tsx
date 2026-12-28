import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, DatePicker, Input, Popconfirm, Space } from "antd";
import dayjs from "dayjs";
import { useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { currentDateStyle, formatDate } from "@caseorg/ui/time/zoneTime";
import { scheduleApi, scheduleKeys } from "./api";
import type { ScheduleDetail, ScheduleRow } from "./types";
import { RowStatus } from "./PrivilegeGrid";
import { dateWords } from "./scheduleWords";

/** The Item tab: the row's description, its details and the privilege decision behind it. */
export function PrivilegeRowPanel({ code, schedule, rowId, onRemoved }: {
  code: string; schedule: ScheduleDetail; rowId: number | null; onRemoved: () => void;
}) {
  const row = schedule.rows.find((r) => r.id === rowId);
  if (!row) return <p className="court-note">Choose a row to see its privilege claim and write its description.</p>;
  return <RowDetails key={`${row.id}-${row.description}`} code={code} schedule={schedule} row={row} onRemoved={onRemoved} />;
}

function RowDetails({ code, schedule, row, onRemoved }: { code: string; schedule: ScheduleDetail; row: ScheduleRow; onRemoved: () => void }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [text, setText] = useState(row.description);
  const draft = !schedule.approved;
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: scheduleKeys.detail(code, schedule.id) });
    void qc.invalidateQueries({ queryKey: scheduleKeys.list(code) });
  };
  const saveDescription = useMutation({
    mutationFn: () => scheduleApi.setDescription(code, schedule.id, row.id, text),
    onSuccess: () => { message.success("Description saved. The privilege review keeps the earlier wording in its history."); refresh(); },
  });
  const setDate = useMutation({
    mutationFn: (value: string | null) => scheduleApi.setDate(code, schedule.id, row.id, value),
    onSuccess: refresh,
    onError: (err: Error) => message.error(err.message),
  });
  const remove = useMutation({
    mutationFn: () => scheduleApi.removeRow(code, schedule.id, row.id),
    onSuccess: () => { refresh(); onRemoved(); },
    onError: (err: Error) => message.error(err.message),
  });
  const descId = `prd-desc-${row.id}`;
  return (
    <div className="court-panel">
      <ItemHead title={`Item ${row.doc_number}`} status={<RowStatus row={row} approved={schedule.approved} />} />
      <PanelSection title="Description on the list">
        <div className="prd-desc">
          {draft ? (
            <>
              <label className="sr-only" htmlFor={descId}>Description</label>
              <Input.TextArea id={descId} value={text} onChange={(e) => setText(e.target.value)} autoSize={{ minRows: 3, maxRows: 8 }}
                maxLength={2000} aria-describedby={`${descId}-help`} />
              <p id={`${descId}-help`} className="muted"
                title="Saving records a new privilege review; the earlier wording stays in its history.">
                Say what the document is, not what it says: “Email to lawyer seeking advice”.
              </p>
              <Space wrap>
                <Button size="small" type="primary" disabled={text.trim() === row.description.trim()}
                  loading={saveDescription.isPending} onClick={() => saveDescription.mutate()}>Save description</Button>
              </Space>
              {saveDescription.isError && <Alert type="error" title={saveDescription.error.message} />}
            </>
          ) : (
            <p>{row.description || "—"}</p>
          )}
        </div>
      </PanelSection>
      <PanelSection title="Item details">
        <PropertyList>
          <Prop label="Evidence">
            <RefLink to={evidenceUrl(code, row.label)}><span className="mono">{row.label}</span></RefLink>
            {row.version ? ` · version ${row.version}` : ""} <span className="muted">(not printed on the list)</span>
          </Prop>
          <Prop label="Date">
            {draft && row.date_editable ? (
              <DatePicker size="small" aria-label={`Date of item ${row.doc_number}`} format={[currentDateStyle(), "YYYY-MM-DD"]}
                value={row.doc_date ? dayjs(row.doc_date) : null}
                onChange={(d) => setDate.mutate(d ? d.format("YYYY-MM-DD") : null)} />
            ) : (
              <>{dateWords(row.doc_date)}{draft && !row.date_editable && <span className="muted"> (from the evidence details)</span>}</>
            )}
          </Prop>
          <Prop label="Kept back as">{row.grounds || "—"}</Prop>
          {row.listed_on && <Prop label="Date listed">{formatDate(row.listed_on)}</Prop>}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Your privilege decision">
        <PropertyList>
          <Prop label="Review">{row.assessment.state_label}</Prop>
          <Prop label="Applies to">{row.assessment.applies_to}</Prop>
          <Prop label="Reviewed">{formatDate(row.assessment.reviewed_at)} by {row.assessment.reviewer}</Prop>
        </PropertyList>
        <p className="muted">Your private reasons stay in the evidence review and never appear on the list.</p>
      </PanelSection>
      {draft && row.state === "claim_changed" && (
        <div className="prd-pad">
          <p>The privilege claim for this document has changed or been withdrawn.</p>
          <Popconfirm title={`Remove item ${row.doc_number} from this version?`} okText="Remove" cancelText="Keep"
            onConfirm={() => remove.mutate()}>
            <Button size="small" danger loading={remove.isPending}>Remove from the list…</Button>
          </Popconfirm>
        </div>
      )}
    </div>
  );
}

/** The Version tab: the state of this version and what is left to fix. */
export function ScheduleSummaryPanel({ schedule }: { schedule: ScheduleDetail }) {
  return (
    <div className="court-panel">
      <PanelSection title={`Version ${schedule.number}`}>
        <PropertyList>
          <Prop label="State">
            {schedule.approved
              ? `Approved${schedule.approved_at ? ` on ${formatDate(schedule.approved_at)}` : ""}${schedule.approved_by ? ` by ${schedule.approved_by}` : ""}. It never changes.`
              : "Draft: it follows your privilege reviews until you approve it."}
          </Prop>
          <Prop label="Documents">{schedule.rows.length}</Prop>
          {!schedule.approved && (
            <Prop label="Check">{schedule.problems.length ? `${schedule.problems.length} to fix before approving.` : "Ready to approve."}</Prop>
          )}
        </PropertyList>
        {!schedule.approved && schedule.problems.length > 0 && (
          <ul className="court-lines">{schedule.problems.map((p) => <li key={`${p.code}-${p.row_id}`}>{p.message}</li>)}</ul>
        )}
      </PanelSection>
    </div>
  );
}
