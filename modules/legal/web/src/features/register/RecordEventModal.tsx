import { formatDate } from "@caseorg/ui/time/zoneTime";
import { DeleteOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type ClaimRow, type ProceedingParty } from "@caseorg/api-client/api";
import { PartySelect } from "@caseorg/ui/parties/PartySelect";
import { PartyIdsSelect } from "@caseorg/ui/parties/PartySelections";
import { listRegister, recordCourtTimelineEvent, recordRegisterEvent, updateRegisterEvent } from "./api";
import type { ProceduralEventRow, RegisterFamilyDetail } from "./types";

const EVENT_KINDS = [
  { value: "filed", label: "Filed at registry" },
  { value: "served", label: "Served on party" },
  { value: "received", label: "Received (correspondence / delivery)" },
  { value: "filing_returned", label: "Returned / rejected by registry" },
  { value: "sworn", label: "Sworn / affirmed" },
  { value: "issued", label: "Issued" },
  { value: "heard", label: "Hearing / appearance" },
  { value: "adjourned", label: "Adjourned / reset" },
  { value: "pronounced", label: "Pronounced" },
  { value: "entered", label: "Order entered" },
  { value: "amended_orally", label: "Oral amendment granted" },
  { value: "struck_in_part", label: "Struck out in part" },
  { value: "struck_out", label: "Struck out" },
  { value: "withdrawn", label: "Withdrawn or discontinued" },
  { value: "replaced", label: "Replaced by another document" },
  { value: "reinstated", label: "Put back in force" },
  { value: "direction", label: "Court direction" },
  { value: "complied", label: "Compliance / production" },
  { value: "note", label: "Procedural note" },
];

/** What an event does to the document, shown under the event type. */
const EFFECTS: Record<string, string> = {
  amended_orally: "Say in the notes what was allowed. Pleading history mentions it until an amended version is added.",
  struck_in_part: "Say in the notes which paragraphs. Pleading history mentions it until an amended version is added.",
  struck_out: "From this date the document is no longer in force. Its versions and links stay.",
  withdrawn: "From this date the document is no longer in force. Its versions and links stay.",
  replaced: "From this date the other document is in force instead, for example a consolidated claim.",
  reinstated: "From this date the document is in force again.",
};

const METHODS = [
  { value: "email", label: "Email service" },
  { value: "personal", label: "Personal service" },
  { value: "ordinary", label: "Ordinary service" },
  { value: "cso", label: "CSO / e-filing" },
  { value: "fax", label: "Fax" },
  { value: "mail", label: "Mail" },
  { value: "other", label: "Other" },
];

interface RecipientDraft {
  party_id: number | null;
  recipient_name: string;
  method: string;
  served_on: string;
  acknowledged: boolean;
}

interface Props {
  code: string;
  family?: RegisterFamilyDetail | null;
  open: boolean;
  onClose: () => void;
  parties: ProceedingParty[];
  onSaved?: (updated?: RegisterFamilyDetail) => void;
  /** An event of `family` to correct instead of recording a new one. */
  editing?: ProceduralEventRow | null;
  /** The version a new event starts on (e.g. "Record service" on the original). */
  presetVersionId?: number | null;
}

export function RecordEventModal({ code, family, open, onClose, parties, onSaved, editing, presetVersionId }: Props) {
  const queryClient = useQueryClient();
  const [eventKind, setEventKind] = useState("served");
  const [versionId, setVersionId] = useState<number | null>(
    family?.versions.find((v) => v.is_current)?.id ?? family?.versions[0]?.id ?? null,
  );
  const [actorId, setActorId] = useState<number | null>(family?.party?.id ?? null);
  const [eventDate, setEventDate] = useState("");
  const [certainty, setCertainty] = useState("confirmed");
  const [title, setTitle] = useState("");
  const [corrLabel, setCorrLabel] = useState("");
  const [notes, setNotes] = useState("");
  const [recipients, setRecipients] = useState<RecipientDraft[]>([]);
  const [docFamilyId, setDocFamilyId] = useState<number | null>(null);
  const [claimLocalId, setClaimLocalId] = useState<string>("");
  const [replacedBy, setReplacedBy] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The modal stays mounted while the selected document changes; start each opening fresh so the
  // version and acting party belong to the document being recorded against.
  useEffect(() => {
    if (!open) return;
    setDocFamilyId(null);
    setReplacedBy(editing?.replaced_by?.id ?? null);
    setError(null);
    if (editing) {
      setEventKind(editing.event_kind);
      setVersionId(editing.family_version_id);
      setActorId(editing.actor_id);
      setEventDate(editing.event_date ?? "");
      setCertainty(editing.certainty === "unknown" ? "confirmed" : editing.certainty);
      setTitle(editing.title);
      setCorrLabel(editing.source_correspondence?.label ?? "");
      setNotes(editing.notes);
      setRecipients(
        editing.recipients.map((r) => ({
          party_id: r.party_id,
          recipient_name: r.recipient_name,
          method: r.method,
          served_on: r.served_on ?? "",
          acknowledged: r.acknowledged,
        })),
      );
      setClaimLocalId(editing.claim?.local_id ?? "");
      return;
    }
    setEventKind("served");
    setVersionId(presetVersionId ?? family?.versions.find((v) => v.is_current)?.id ?? family?.versions[0]?.id ?? null);
    setActorId(family?.party?.id ?? null);
    setEventDate("");
    setCertainty("confirmed");
    setTitle("");
    setCorrLabel("");
    setNotes("");
    setRecipients([]);
    setClaimLocalId("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, family?.id, editing?.id, presetVersionId]);

  // From the court process timeline (no document in hand) the event can still be tied to a
  // register document; from either entry point it can be tied to a claim, which the timeline's
  // claim filter relies on.
  const familiesQuery = useQuery({
    queryKey: ["register", code, "picker"],
    queryFn: () => listRegister(code),
    enabled: open && (!family || eventKind === "replaced"),
  });
  const claimsQuery = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: open,
  });

  const showRecipients = eventKind === "served" || eventKind === "received";

  function addRecipient() {
    setRecipients((r) => [
      ...r,
      { party_id: null, recipient_name: "", method: "email", served_on: eventDate, acknowledged: false },
    ]);
  }

  function selectRecipients(ids: number[]) {
    setRecipients((current) => {
      const kept = current.filter((row) => row.party_id === null || ids.includes(row.party_id));
      const existing = new Set(kept.map((row) => row.party_id));
      const added = ids.filter((id) => !existing.has(id)).map((id) => ({
        party_id: id,
        recipient_name: parties.find((party) => party.id === id)?.name ?? "",
        method: "email",
        served_on: eventDate,
        acknowledged: false,
      }));
      return [...kept, ...added];
    });
  }

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      const payload = {
        family_version_id: versionId,
        event_kind: eventKind,
        ...(eventKind === "replaced" ? { replaced_by_id: replacedBy } : {}),
        actor_id: actorId,
        event_date: eventDate || null,
        certainty: eventDate ? certainty : "unknown",
        title: title.trim() || undefined,
        source_correspondence_label: corrLabel.trim() || undefined,
        notes,
        claim_local_id: claimLocalId || undefined,
        recipients: showRecipients
          ? recipients.filter((r) => r.party_id || r.recipient_name.trim()).map((r) => ({
              ...r,
              served_on: r.served_on || eventDate || null,
            }))
          : [],
      };
      if (family && editing) {
        const updated = await updateRegisterEvent(code, family.id, editing.id, {
          ...payload,
          title: title.trim(),
          source_correspondence_label: corrLabel.trim(),
          claim_local_id: undefined,
        });
        queryClient.invalidateQueries({ queryKey: ["register", code] });
        queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
        onSaved?.(updated);
      } else if (family) {
        const updated = await recordRegisterEvent(code, family.id, payload);
        queryClient.invalidateQueries({ queryKey: ["register", code] });
        queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
        onSaved?.(updated);
      } else {
        await recordCourtTimelineEvent(code, { ...payload, family_id: docFamilyId ?? undefined });
        if (docFamilyId) {
          queryClient.invalidateQueries({ queryKey: ["register", code] });
          queryClient.invalidateQueries({ queryKey: ["register-detail", code, docFamilyId] });
        }
        queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
        onSaved?.();
      }
      setTitle("");
      setNotes("");
      setRecipients([]);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onCancel={onClose}
      onOk={submit}
      confirmLoading={busy}
      title={
        editing
          ? `Edit event — ${family?.display_label ?? ""}`
          : family
            ? `Record event — ${family.display_label}`
            : "Record court process event"
      }
      okText={editing ? "Save changes" : "Record event"}
      width={600}
      destroyOnHidden
    >
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Event type</span>
            <Select aria-label="Event type" value={eventKind} onChange={setEventKind} options={EVENT_KINDS} />
          </div>
          {family && family.versions.length > 0 && (
            <div className="reg-field">
              <span className="reg-field-label">Version</span>
              <Select aria-label="Version"
                allowClear
                value={versionId ?? undefined}
                onChange={(v) => setVersionId(v ?? null)}
                options={family.versions.map((v) => ({
                  value: v.id,
                  label: `v${v.version_number} · ${v.role_label}${v.is_current ? " (current)" : ""}`,
                }))}
              />
            </div>
          )}
        </div>

        {EFFECTS[eventKind] && <p className="muted reg-event-effect">{EFFECTS[eventKind]}</p>}
        {eventKind === "replaced" && (
          <div className="reg-field">
            <span className="reg-field-label">Document that replaced it</span>
            <Select aria-label="Document that replaced it"
              showSearch
              value={replacedBy ?? undefined}
              onChange={setReplacedBy}
              placeholder="Choose the new document"
              loading={familiesQuery.isPending}
              filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
              options={(familiesQuery.data?.items ?? []).filter((f) => f.id !== (family?.id ?? docFamilyId)).map((f) => ({
                value: f.id,
                label: f.meaningful_date ? `${f.display_label} (${formatDate(f.meaningful_date)})` : f.display_label,
              }))}
            />
          </div>
        )}

        {!family && (
          <div className="reg-field">
            <span className="reg-field-label">Document (optional)</span>
            <Select aria-label="Document (optional)"
              allowClear
              showSearch
              value={docFamilyId ?? undefined}
              onChange={(v) => setDocFamilyId(v ?? null)}
              placeholder="Link this event to a register document"
              loading={familiesQuery.isPending}
              filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
              options={(familiesQuery.data?.items ?? []).map((f) => ({
                value: f.id,
                label: f.meaningful_date ? `${f.display_label} (${formatDate(f.meaningful_date)})` : f.display_label,
              }))}
            />
          </div>
        )}

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Date (leave blank if unknown)</span>
            <Input aria-label="Date" type="date" value={eventDate} onChange={(e) => setEventDate(e.target.value)} />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Date certainty</span>
            <Select aria-label="Date certainty"
              value={certainty}
              onChange={setCertainty}
              options={[
                { value: "confirmed", label: "Confirmed" },
                { value: "provisional", label: "Provisional" },
                { value: "unknown", label: "Date unknown" },
              ]}
            />
          </div>
        </div>

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Acting party</span>
            <PartySelect label="Acting party" parties={parties} value={actorId} onChange={setActorId} />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Correspondence proof (EV-label)</span>
            <Input aria-label="Correspondence proof (EV-label)" value={corrLabel} onChange={(e) => setCorrLabel(e.target.value)} placeholder="Evidence label" />
          </div>
        </div>

        <div className="reg-field">
          <span className="reg-field-label">Related claim (optional)</span>
          <Select aria-label="Related claim (optional)"
            allowClear
            showSearch
            value={claimLocalId || undefined}
            onChange={(v) => setClaimLocalId(v ?? "")}
            placeholder="Link this event to a claim or issue"
            filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
            options={(claimsQuery.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
          />
        </div>

        <div className="reg-field">
          <span className="reg-field-label">Summary / title</span>
          <Input aria-label="Summary / title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Document served, recipients and method"
          />
        </div>

        {showRecipients && (
          <div className="reg-field">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="reg-field-label">Recipients (per-party service date & method)</span>
              <Button size="small" icon={<PlusOutlined />} onClick={addRecipient}>
                Add recipient
              </Button>
            </div>
            <PartyIdsSelect
              label="Recipient parties"
              placeholder="Choose recipients or a whole side"
              parties={parties}
              value={[...new Set(recipients.flatMap((row) => row.party_id === null ? [] : [row.party_id]))]}
              onChange={selectRecipients}
            />
            {recipients.map((rec, idx) => (
              <div
                key={idx}
                style={{
                  display: "grid",
                  gridTemplateColumns: "1.2fr 1fr 125px auto auto",
                  gap: 6,
                  alignItems: "center",
                }}
              >
                <PartySelect
                  size="small"
                  label="Party served"
                  placeholder="Party"
                  parties={parties}
                  value={rec.party_id}
                  onChange={(v) =>
                    setRecipients((list) =>
                      list.map((item, i) =>
                        i === idx
                          ? {
                              ...item,
                              party_id: v,
                              recipient_name: parties.find((p) => p.id === v)?.name ?? item.recipient_name,
                            }
                          : item,
                      ),
                    )
                  }
                />
                <Select aria-label="Service method"
                  size="small"
                  value={rec.method}
                  onChange={(v) => setRecipients((l) => l.map((it, i) => (i === idx ? { ...it, method: v } : it)))}
                  options={METHODS}
                />
                <Input aria-label="Served on"
                  size="small"
                  type="date"
                  value={rec.served_on}
                  onChange={(e) =>
                    setRecipients((l) => l.map((it, i) => (i === idx ? { ...it, served_on: e.target.value } : it)))
                  }
                />
                <Checkbox
                  checked={rec.acknowledged}
                  onChange={(e) =>
                    setRecipients((l) =>
                      l.map((it, i) => (i === idx ? { ...it, acknowledged: e.target.checked } : it)),
                    )
                  }
                >
                  Ack
                </Checkbox>
                <Button
                  size="small"
                  type="text"
                  danger
                  icon={<DeleteOutlined />}
                  aria-label="Remove recipient"
                  onClick={() => setRecipients((l) => l.filter((_, i) => i !== idx))}
                />
              </div>
            ))}
          </div>
        )}

        <div className="reg-field">
          <span className="reg-field-label">Notes</span>
          <Input.TextArea aria-label="Notes"
            autoSize={{ minRows: 2, maxRows: 4 }}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Hearing outcome, registry rejection reason, or proof details"
          />
        </div>
      </div>
    </Modal>
  );
}
