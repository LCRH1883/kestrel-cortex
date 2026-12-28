import { CopyOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import { App as AntApp, Button, Select } from "antd";
import { useState } from "react";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { EditProp, ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import {
  CLASSIFICATION_OPTIONS, promoteCorrespondenceToEvidence, STATUS_OPTIONS, type CaseCorrespondenceEntry, type ParticipantRef,
  type RecipientDirectory,
} from "./api";
import { ParticipantPicker } from "./ParticipantPicker";

type Update = UseMutationResult<CaseCorrespondenceEntry, Error, Record<string, unknown>>;
const TONE = { draft: "neutral", ready_for_signature: "warn", signed: "ok", sent: "ok", received: "info", superseded: "neutral" } as const;

/** Who the letter is from and to, how and when it went, how it is classified, and its evidence copy. */
export function LetterDetailsTab({ code, entry, directory, update, onError }: {
  code: string;
  entry: CaseCorrespondenceEntry;
  directory?: RecipientDirectory;
  update: Update;
  onError: (err: Error) => void;
}) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const promote = useMutation({
    mutationFn: () => promoteCorrespondenceToEvidence(code, entry.id),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ["case-correspondence", code] });
      void qc.invalidateQueries({ queryKey: ["evidence", code] });
      message.success(res.promoted_evidence ? `Copied to Evidence as ${res.promoted_evidence.label}` : "Copied to Evidence");
    },
    onError,
  });
  const people = (label: string, field: "from_entries" | "to_entries" | "cc_entries", empty: string) => (
    <EditProp label={label} empty={empty}
      value={entry[field].length > 0 && (
        <span className="letter-people">{entry[field].map((p, i) => <span key={i} className="chip chip--person">{p.name || p.email}</span>)}</span>
      )}
      edit={(done) => <PeopleEditor label={label} start={entry[field]} directory={directory} saving={update.isPending} onCancel={done}
        onSave={(next) => update.mutate({ [field]: next }, { onSuccess: done })} />} />
  );
  const choice = (field: "classification" | "status", label: string, options: { value: string; label: string }[], value: string) => (
    <EditProp label={label} empty="Choose" value={value}
      edit={(done) => (
        <Select autoFocus defaultOpen aria-label={label} className="letter-choice" value={entry[field]} options={options}
          onChange={(next) => update.mutate({ [field]: next }, { onSuccess: done })} onBlur={done} />
      )} />
  );
  return (
    <>
      <ItemHead meta={entry.channel_label} title={entry.subject}
        status={<StatusChip tone={TONE[entry.status]}>{entry.status_label}</StatusChip>} />
      <PanelSection title="Letter" extra={<RecordLinks code={code} source={`letter:${entry.id}`} />}>
        <PropertyList>
          {people("From", "from_entries", "Add the sender")}
          {people("To", "to_entries", "Add a recipient")}
          {people("Cc", "cc_entries", "Add someone")}
          <Prop label="Date on letter">{formatDate(entry.correspondence_date) || null}</Prop>
          {entry.signed_on && <Prop label="Signed">{formatDate(entry.signed_on)}</Prop>}
          {entry.sent_on && <Prop label="Sent">{formatDate(entry.sent_on)}</Prop>}
          <Prop label="Sent by">{entry.delivery_method_label}</Prop>
          <Prop label="Direction">{entry.direction_label}</Prop>
          {choice("classification", "Classification", CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label })),
            entry.classification === "other" && entry.classification_custom_label || entry.classification_label)}
          {choice("status", "Stage", [...STATUS_OPTIONS], entry.status_label)}
          {entry.source_email && (
            <Prop label="Email"><RefLink to={correspondenceUrl(code, entry.source_email.label)}>{entry.source_email.label}</RefLink></Prop>
          )}
          {entry.notes && <Prop label="Notes">{entry.notes}</Prop>}
        </PropertyList>
      </PanelSection>
      <PanelSection title="Evidence copy">
        {entry.promoted_evidence ? (
          <RefLink to={evidenceUrl(code, entry.promoted_evidence.label)}>{entry.promoted_evidence.label}</RefLink>
        ) : (
          <div className="letter-edit">
            <span className="letter-note">None yet. The letter stays here when you make one.</span>
            <span><Button icon={<CopyOutlined />} loading={promote.isPending} onClick={() => promote.mutate()}>Copy to evidence</Button></span>
          </div>
        )}
      </PanelSection>
    </>
  );
}

function PeopleEditor({ label, start, directory, saving, onSave, onCancel }: {
  label: string;
  start: ParticipantRef[];
  directory?: RecipientDirectory;
  saving: boolean;
  onSave: (next: ParticipantRef[]) => void;
  onCancel: () => void;
}) {
  const [value, setValue] = useState(start);
  return (
    <div className="letter-edit">
      <ParticipantPicker directory={directory} value={value} onChange={setValue} label={label} placeholder="Choose people…" />
      <div className="letter-line">
        <Button size="small" type="primary" loading={saving} onClick={() => onSave(value)}>Save</Button>
        <Button size="small" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}
