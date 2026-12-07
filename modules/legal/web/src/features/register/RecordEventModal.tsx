import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select } from "antd";
import { useEffect, useState } from "react";
import { api, type ClaimRow, type ProceedingParty } from "@caseorg/api-client/api";
import { listRegister, recordCourtTimelineEvent, recordRegisterEvent } from "./api";
import type { RegisterFamilyDetail } from "./types";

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
  { value: "direction", label: "Court direction" },
  { value: "complied", label: "Compliance / production" },
  { value: "note", label: "Procedural note" },
];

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
}

export function RecordEventModal({ code, family, open, onClose, parties, onSaved }: Props) {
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The modal stays mounted while the selected document changes; start each opening fresh so the
  // version and acting party belong to the document being recorded against.
  useEffect(() => {
    if (!open) return;
    setEventKind("served");
    setVersionId(family?.versions.find((v) => v.is_current)?.id ?? family?.versions[0]?.id ?? null);
    setActorId(family?.party?.id ?? null);
    setEventDate("");
    setCertainty("confirmed");
    setTitle("");
    setCorrLabel("");
    setNotes("");
    setRecipients([]);
    setDocFamilyId(null);
    setClaimLocalId("");
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, family?.id]);

  // From the court process timeline (no document in hand) the event can still be tied to a
  // register document; from either entry point it can be tied to a claim, which the timeline's
  // claim filter relies on.
  const familiesQuery = useQuery({
    queryKey: ["register", code, "picker"],
    queryFn: () => listRegister(code),
    enabled: open && !family,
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

  async function submit() {
    setError(null);
    setBusy(true);
    try {
      const payload = {
        family_version_id: versionId,
        event_kind: eventKind,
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
      if (family) {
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
      title={family ? `Record event — ${family.display_label}` : "Record court process event"}
      okText="Record event"
      width={600}
      destroyOnHidden
    >
      <div className="reg-form-grid">
        {error && <Alert type="error" showIcon title={error} />}

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Event type</span>
            <Select value={eventKind} onChange={setEventKind} options={EVENT_KINDS} />
          </div>
          {family && family.versions.length > 0 && (
            <div className="reg-field">
              <span className="reg-field-label">Version</span>
              <Select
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

        {!family && (
          <div className="reg-field">
            <span className="reg-field-label">Document (optional)</span>
            <Select
              allowClear
              showSearch
              value={docFamilyId ?? undefined}
              onChange={(v) => setDocFamilyId(v ?? null)}
              placeholder="Link this event to a register document"
              loading={familiesQuery.isPending}
              filterOption={(input, opt) => String(opt?.label ?? "").toLowerCase().includes(input.toLowerCase())}
              options={(familiesQuery.data?.items ?? []).map((f) => ({
                value: f.id,
                label: f.meaningful_date ? `${f.display_label} (${f.meaningful_date})` : f.display_label,
              }))}
            />
          </div>
        )}

        <div className="reg-form-row2">
          <div className="reg-field">
            <span className="reg-field-label">Date (leave blank if unknown)</span>
            <Input type="date" value={eventDate} onChange={(e) => setEventDate(e.target.value)} />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Date certainty</span>
            <Select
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
            <Select
              allowClear
              value={actorId ?? undefined}
              onChange={(v) => setActorId(v ?? null)}
              placeholder="Select party"
              options={parties.map((p) => ({ value: p.id, label: `${p.name} (${p.role_label})` }))}
            />
          </div>
          <div className="reg-field">
            <span className="reg-field-label">Correspondence proof (EV-label)</span>
            <Input value={corrLabel} onChange={(e) => setCorrLabel(e.target.value)} placeholder="e.g. EV-0024" />
          </div>
        </div>

        <div className="reg-field">
          <span className="reg-field-label">Related claim (optional)</span>
          <Select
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
          <Input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. Served Amended NOCC on Defendants by email"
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
                <Select
                  size="small"
                  allowClear
                  placeholder="Party"
                  value={rec.party_id ?? undefined}
                  onChange={(v) =>
                    setRecipients((list) =>
                      list.map((item, i) =>
                        i === idx
                          ? {
                              ...item,
                              party_id: v ?? null,
                              recipient_name: parties.find((p) => p.id === v)?.name ?? item.recipient_name,
                            }
                          : item,
                      ),
                    )
                  }
                  options={parties.map((p) => ({ value: p.id, label: p.name }))}
                />
                <Select
                  size="small"
                  value={rec.method}
                  onChange={(v) => setRecipients((l) => l.map((it, i) => (i === idx ? { ...it, method: v } : it)))}
                  options={METHODS}
                />
                <Input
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
          <Input.TextArea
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
