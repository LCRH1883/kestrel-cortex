import { EditOutlined } from "@caseorg/ui/icons";
import { Button, Input, InputNumber, Select } from "antd";
import { useState } from "react";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { useMenuKit } from "../claims/menuKit";
import { useCourtTimeChoice } from "../calendar/useCourtTimeChoice";
import { createHearingOccurrence, updateHearingOccurrence } from "./api";
import { hearingMenu } from "./applicationMenus";
import { AddToggle, SectionError } from "./applicationParts";
import { courtWallClock, formatHearingTime } from "./hearingTime";
import { HEARING_STATUS_OPTIONS, labelFor, type HearingOccurrenceItem, type HearingStatus } from "./types";

interface Draft {
  status: HearingStatus | string;
  scheduledFor: string;
  originalTime?: string;
  duration: number | null;
  location: string;
  judge: string;
  whatHappened: string;
  directions: string;
}

const EMPTY: Draft = {
  status: "set",
  scheduledFor: "",
  duration: 30,
  location: "",
  judge: "",
  whatHappened: "",
  directions: "",
};

function draftFrom(h: HearingOccurrenceItem): Draft {
  const scheduledFor = courtWallClock(h.scheduled_for);
  return {
    status: h.status,
    scheduledFor,
    originalTime: scheduledFor,
    duration: h.duration_minutes ?? null,
    location: h.location ?? "",
    judge: h.judicial_officer ?? "",
    whatHappened: h.what_happened ?? "",
    directions: h.directions ?? "",
  };
}

interface Props {
  code: string;
  appId: number;
  hearings: HearingOccurrenceItem[];
  onChanged: () => Promise<void>;
}

/** Every hearing of an application, with add and edit in place. */
export function HearingSection({ code, appId, hearings, onChanged }: Props) {
  const [error, onError] = useState<string | null>(null);
  /** "new" while adding, a hearing id while editing that hearing, null otherwise. */
  const [editing, setEditing] = useState<"new" | number | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const clock = useCourtTimeChoice();
  const [busy, setBusy] = useState(false);
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));

  function startAdd() {
    clock.clear();
    onError(null);
    setDraft(EMPTY);
    setEditing(editing === "new" ? null : "new");
  }

  function startEdit(h: HearingOccurrenceItem) {
    clock.clear();
    onError(null);
    setDraft(draftFrom(h));
    setEditing(h.id);
  }

  async function save() {
    onError(null);
    setBusy(true);
    const body = {
      status: draft.status,
      scheduled_for: clock.value("scheduled_for", draft.scheduledFor, draft.originalTime),
      duration_minutes: draft.duration,
      location: draft.location.trim(),
      judicial_officer: draft.judge.trim(),
      what_happened: draft.whatHappened.trim(),
      directions: draft.directions.trim(),
    };
    try {
      if (editing === "new") await createHearingOccurrence(code, appId, body);
      else if (editing != null) await updateHearingOccurrence(code, appId, editing, body);
      setEditing(null);
      await onChanged();
    } catch (err) {
      if (!clock.ask(err)) onError(err instanceof Error ? err.message : "Could not save the hearing.");
    } finally {
      setBusy(false);
    }
  }

  async function changeStatus(hearingId: number, status: string) {
    onError(null);
    try {
      await updateHearingOccurrence(code, appId, hearingId, { status });
      await onChanged();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not update hearing status.");
    }
  }

  const form = (
    <div className="apps-inline-form">
      <div className="apps-form-grid">
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-status">Status</label>
          <Select id="hrg-status" size="small" value={draft.status} onChange={(v) => set({ status: v })} options={HEARING_STATUS_OPTIONS} />
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-when">Date and time</label>
          <Input
            id="hrg-when"
            size="small"
            type="datetime-local"
            value={draft.scheduledFor}
            onChange={(e) => { clock.clear("scheduled_for"); set({ scheduledFor: e.target.value }); }}
          />
          {clock.question("scheduled_for")}
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-duration">Duration (minutes)</label>
          <InputNumber
            id="hrg-duration"
            size="small"
            min={5}
            step={15}
            className="apps-wide"
            value={draft.duration}
            onChange={(v) => set({ duration: v })}
          />
        </div>
      </div>
      <div className="apps-form-grid">
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-location">Location or courtroom</label>
          <Input
            id="hrg-location"
            size="small"
            placeholder="Courthouse and hearing room"
            value={draft.location}
            onChange={(e) => set({ location: e.target.value })}
          />
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-judge">Judicial officer</label>
          <Input
            id="hrg-judge"
            size="small"
            placeholder="Judicial title"
            value={draft.judge}
            onChange={(e) => set({ judge: e.target.value })}
          />
        </div>
      </div>
      {editing !== "new" && (
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-happened">What happened</label>
          <Input.TextArea
            id="hrg-happened"
            size="small"
            rows={2}
            placeholder="Outcome of the appearance, time used, who attended…"
            value={draft.whatHappened}
            onChange={(e) => set({ whatHappened: e.target.value })}
          />
        </div>
      )}
      <div className="apps-field">
        <label className="apps-field-label" htmlFor="hrg-directions">Directions or notes</label>
        <Input.TextArea
          id="hrg-directions"
          size="small"
          rows={2}
          placeholder="Pre-hearing directions, time estimates, or adjournment terms…"
          value={draft.directions}
          onChange={(e) => set({ directions: e.target.value })}
        />
      </div>
      <div className="apps-form-actions">
        <Button size="small" onClick={() => setEditing(null)}>
          Cancel
        </Button>
        <Button size="small" type="primary" loading={busy} onClick={save}>
          Save hearing
        </Button>
      </div>
    </div>
  );

  return (
    <PanelSection title="Hearing" count={hearings.length} extra={
      <AddToggle open={editing === "new"} name="Add hearing occurrence" onClick={startAdd} />
    }>
      <SectionError error={error} onClose={() => onError(null)} />
      {editing === "new" && form}
      {hearings.length === 0 && editing !== "new" && <p className="muted">No hearing is set yet.</p>}
      <ul className="court-lines">
        {hearings.map((hrg, idx) => {
          const n = hrg.sequence_number ?? hrg.occurrence_number ?? idx + 1;
          const status = labelFor(HEARING_STATUS_OPTIONS, hrg.status, hrg.status_label);
          return (
            <li key={hrg.id} {...rowMenu.bind(() => hearingMenu(kit, hrg, {
              edit: () => startEdit(hrg), editing: editing === hrg.id, setStatus: (st) => changeStatus(hrg.id, st),
            }))}>
              <div className="court-line">
                <div className="cell2">
                  <span className="cell2-main num">{formatHearingTime(hrg.scheduled_for) || "Date to be set"}</span>
                  {hrg.scheduled_occurrence && <span className="muted">{hrg.scheduled_occurrence}</span>}
                  <span className="cell2-sub">
                    {hrg.location && <span>{hrg.location}</span>}
                    {hrg.duration_minutes != null && <span>{hrg.duration_minutes} minutes</span>}
                    {hrg.judicial_officer && <span>{hrg.judicial_officer}</span>}
                  </span>
                  <span>
                    <PickMenu label={`Status of hearing ${n}`} hideLabel value={String(hrg.status)}
                      onChange={(st) => void changeStatus(hrg.id, st)}
                      options={HEARING_STATUS_OPTIONS.some((o) => o.value === hrg.status) ? HEARING_STATUS_OPTIONS
                        : [{ value: String(hrg.status), label: status }, ...HEARING_STATUS_OPTIONS]} />
                  </span>
                </div>
                <Button size="small" type="text" icon={<EditOutlined aria-hidden />} disabled={editing === hrg.id} title="Edit"
                  onClick={() => startEdit(hrg)} aria-label={`Edit hearing ${n}`} />
              </div>
              {editing === hrg.id ? form : (
                <>
                  {hrg.what_happened && <p className="apps-block-text"><strong>What happened:</strong> {hrg.what_happened}</p>}
                  {hrg.directions && <p className="apps-block-text"><strong>Directions:</strong> {hrg.directions}</p>}
                </>
              )}
            </li>
          );
        })}
      </ul>
      {rowMenu.menu}
    </PanelSection>
  );
}
