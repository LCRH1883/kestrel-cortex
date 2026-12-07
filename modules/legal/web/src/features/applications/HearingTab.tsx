import { CalendarOutlined, ClockCircleOutlined, EditOutlined, PlusOutlined } from "@ant-design/icons";
import { Button, Input, InputNumber, Select } from "antd";
import { useState } from "react";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useMenuKit } from "../claims/menuKit";
import { createHearingOccurrence, updateHearingOccurrence } from "./api";
import { hearingMenu } from "./applicationMenus";
import { courtWallClock, formatHearingTime } from "./hearingTime";
import { HEARING_STATUS_OPTIONS, type HearingOccurrenceItem, type HearingStatus } from "./types";

/** datetime-local value sent as is: the server reads a time without an offset as court time. */
function fromLocalInput(value: string): string | null {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value) ? value : null;
}

interface Draft {
  status: HearingStatus | string;
  scheduledFor: string;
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
  return {
    status: h.status,
    scheduledFor: courtWallClock(h.scheduled_for),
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
  onError: (message: string | null) => void;
}

/** Hearing tab: every hearing occurrence of an application, with add and edit in place. */
export function HearingTab({ code, appId, hearings, onChanged, onError }: Props) {
  /** "new" while adding, a hearing id while editing that hearing, null otherwise. */
  const [editing, setEditing] = useState<"new" | number | null>(null);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [busy, setBusy] = useState(false);
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...d, ...patch }));

  function startAdd() {
    setDraft(EMPTY);
    setEditing(editing === "new" ? null : "new");
  }

  function startEdit(h: HearingOccurrenceItem) {
    setDraft(draftFrom(h));
    setEditing(h.id);
  }

  async function save() {
    onError(null);
    setBusy(true);
    const body = {
      status: draft.status,
      scheduled_for: fromLocalInput(draft.scheduledFor),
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
      onError(err instanceof Error ? err.message : "Could not save the hearing.");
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
            onChange={(e) => set({ scheduledFor: e.target.value })}
          />
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-duration">Duration (minutes)</label>
          <InputNumber
            id="hrg-duration"
            size="small"
            min={5}
            step={15}
            style={{ width: "100%" }}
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
            placeholder="e.g. Vancouver Law Courts, Chambers"
            value={draft.location}
            onChange={(e) => set({ location: e.target.value })}
          />
        </div>
        <div className="apps-field">
          <label className="apps-field-label" htmlFor="hrg-judge">Judicial officer</label>
          <Input
            id="hrg-judge"
            size="small"
            placeholder="e.g. Justice / Associate Judge…"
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
    <div className="apps-tab-body">
      <div className="apps-item-head">
        <span style={{ fontSize: 12, color: "var(--c-text-3)" }}>
          Track multiple hearing dates, adjournments, continuations, and judicial directions.
        </span>
        <Button size="small" type={editing === "new" ? "default" : "primary"} icon={<PlusOutlined />} onClick={startAdd}>
          {editing === "new" ? "Cancel" : "Add hearing occurrence"}
        </Button>
      </div>

      {editing === "new" && form}

      {hearings.length === 0 ? (
        <div className="apps-empty">No hearing occurrences scheduled yet.</div>
      ) : (
        <div>
          {hearings.map((hrg, idx) => (
            <div
              key={hrg.id}
              className="apps-item"
              {...rowMenu.bind(() =>
                hearingMenu(kit, hrg, {
                  edit: () => startEdit(hrg),
                  editing: editing === hrg.id,
                  setStatus: (st) => changeStatus(hrg.id, st),
                }),
              )}
            >
              <div className="apps-item-head">
                <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                  <CalendarOutlined style={{ color: "var(--c-text-3)" }} />
                  <strong className="num">Hearing #{hrg.sequence_number ?? hrg.occurrence_number ?? idx + 1}</strong>
                  <span className="num">{formatHearingTime(hrg.scheduled_for) || "Date to be set"}</span>
                  {hrg.duration_minutes != null && (
                    <span className="apps-pill num">
                      <ClockCircleOutlined /> {hrg.duration_minutes} min
                    </span>
                  )}
                  {hrg.location && <span className="muted">{hrg.location}</span>}
                  {hrg.judicial_officer && <span className="apps-pill">{hrg.judicial_officer}</span>}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Select
                    size="small"
                    style={{ width: 155 }}
                    value={hrg.status}
                    onChange={(v) => changeStatus(hrg.id, v)}
                    options={HEARING_STATUS_OPTIONS}
                    aria-label={`Status of hearing ${hrg.sequence_number ?? idx + 1}`}
                  />
                  <Button
                    size="small"
                    icon={<EditOutlined />}
                    disabled={editing === hrg.id}
                    onClick={() => startEdit(hrg)}
                    aria-label={`Edit hearing ${hrg.sequence_number ?? idx + 1}`}
                  >
                    Edit
                  </Button>
                </div>
              </div>
              {editing === hrg.id ? (
                form
              ) : (
                <>
                  {hrg.what_happened && (
                    <div className="apps-block-text">
                      <strong>What happened:</strong> {hrg.what_happened}
                    </div>
                  )}
                  {hrg.directions && (
                    <div className="apps-block-text">
                      <strong>Directions:</strong> {hrg.directions}
                    </div>
                  )}
                </>
              )}
            </div>
          ))}
        </div>
      )}
      {rowMenu.menu}
    </div>
  );
}
